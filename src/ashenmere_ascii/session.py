"""Application state and media jobs shared independently of the Qt view."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, fields, replace
from fractions import Fraction
import json
import logging
from pathlib import Path
from queue import Empty, SimpleQueue
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic
import math

import av

from .studio_engine import (
    Settings, Source, Renderer, crop_bounds, export, export_timing, grid_geometry,
    migrate_settings, playback_timing,
)
from .studio_timing import rational
from .workspace import (
    QUICK_CANVASES, TIMING_FIELDS, PreviewRenderer, sharp_size, source_description,
    source_size, source_timing, startup_settings, timing_number,
)

SETTING_FIELDS = fields(Settings)
MEDIA_FORMATS = ('GIF', 'MP4', 'APNG', 'PNG', 'TXT')
log = logging.getLogger(__name__)


def _discard_import(job):
    if job.cancelled():
        return
    error = job.exception()
    if error is not None:
        if not isinstance(error, InterruptedError):
            log.debug('Discarded failed import job', exc_info=error)
        return
    try:
        job.result()[0].close()
    except Exception:
        log.warning('Failed to close discarded source', exc_info=True)


def read_source(kind, path, cancel):
    source = Source(kind, path, cancel=cancel)
    try:
        frame = source.frame(0)
        height, width = frame.shape[:2]
        has_audio = False
        if source.cap is not None:
            if source.clock is not None:
                has_audio = source.clock.has_audio
            else:
                try:
                    with av.open(path) as container:
                        has_audio = bool(container.streams.audio)
                except (OSError, av.FFmpegError):
                    has_audio = True
        return source, source.original_size or (width, height), frame, has_audio
    except BaseException:
        source.close()
        raise


def read_project(path):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(data, dict) or not isinstance(data.get('settings'), dict):
        raise ValueError('This file does not contain Ashenmere ASCII project settings.')
    timing = data.get('timing_exact', {})
    if not isinstance(timing, dict):
        raise ValueError('Invalid project timing.')
    values = data['settings']
    try:
        for name in TIMING_FIELDS:
            if name in timing:
                values[name] = rational(timing[name])
    except (ValueError, ZeroDivisionError) as error:
        raise ValueError(f'Invalid project timing for {name}.') from error
    if data.get('use_source_fps') is True:
        values['fps'] = None
    try:
        settings, notes = migrate_settings(values)
    except (TypeError, OverflowError) as error:
        raise ValueError('Invalid project settings.') from error
    source = data.get('source')
    if not source:
        raise ValueError('Procedural scenes were removed. Open the original media instead.')
    if not isinstance(source, str):
        raise ValueError('The project source must be a media file path.')
    return source, settings, 'timing_exact' not in data, notes


def write_project(path, kind, source_path, settings, source):
    path = Path(path)
    if source_path:
        original = Path(source_path)
        if path.resolve() == original.resolve() or (path.exists() and original.exists() and path.samefile(original)):
            raise ValueError('Cannot overwrite source media.')
    values = asdict(settings)
    if settings.fps is None:
        values['fps'] = min(120, max(1, rational(source.source_fps or 24)))
    exact = {name: str(values[name]) for name in TIMING_FIELDS}
    for name in TIMING_FIELDS:
        values[name] = float(values[name])
    data = dict(version=2, kind=kind, source=source_path, settings=values,
                timing_exact=exact, use_source_fps=settings.fps is None)
    with TemporaryDirectory(dir=path.parent) as folder:
        draft = Path(folder) / 'project.json'
        draft.write_text(json.dumps(data, indent=2), encoding='utf-8')
        draft.replace(path)


class Session:
    def __init__(self):
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='preview')
        self.renderer = PreviewRenderer()
        self.source = self.path = self.aspect = self.crop_frame = self.image = None
        self.kind = 'Media'
        self.source_info = ''
        self.canvas = 'Auto (sharp)'
        self.formats = ('PNG', 'TXT')
        self.format = 'PNG'
        self.mode = 'ASCII'
        self.zoom = 'Fit'
        self.viewport = (640, 480)
        self.running = False
        self.position = self.duration = self.last_position = 0.
        self.t0 = monotonic()
        self.status = ''
        self.warning = self.summary = self.grid = self.encoder = ''
        self.valid = False
        self.busy = False
        self.progress_text = self.backend = ''
        self.has_audio = False
        self.fraction = -1.
        self.messages = SimpleQueue()
        self.export_cancel = Event()
        self.preview_cancel = Event()
        self.import_cancel = Event()
        self.pending_import = None
        self.preview_job = self.import_job = self.worker = None
        self.generation = self.revision = 0
        self.last_request = self.job_key = self.timing = None
        self.preview_settings = None
        self.closing = False
        self.settings = {}
        self.exact = {}
        self.apply(startup_settings())

    @property
    def animated(self):
        return self.source is not None and self.source.image is None

    @property
    def video(self):
        return self.source is not None and self.source.cap is not None

    def invalidate(self):
        self.generation += 1
        self.preview_cancel.set()

    def apply(self, settings):
        self.settings = asdict(settings)
        self.exact.clear()
        for name in TIMING_FIELDS:
            value = self.settings[name]
            if value is None:
                self.settings[name] = 'Source'
            elif isinstance(value, Fraction):
                self.settings[name] = timing_number(value)
                self.exact[name] = value

    def get_settings(self):
        values = {}
        for field in SETTING_FIELDS:
            value = self.settings[field.name]
            if field.name in TIMING_FIELDS:
                if field.name == 'fps' and str(value).strip().casefold() == 'source':
                    value = None
                elif field.name in self.exact:
                    value = self.exact[field.name]
                elif math.isfinite(float(value)):
                    value = rational(value)
                else:
                    raise ValueError('Invalid FPS or time range.')
            else:
                value = field.type(value)
            values[field.name] = value
        return Settings(**values).validate()

    def edit(self, name, value):
        self.settings[name] = value
        self.exact.pop(name, None)
        if name == 'ramp':
            self.settings['custom'] = ''
        self.refresh()

    def fit_canvas(self):
        size = QUICK_CANVASES[self.canvas]
        if self.aspect and self.canvas in ('Original size', 'Auto (sharp)'):
            width, height = self.aspect
            x0, y0, x1, y1 = crop_bounds(self.settings['crop'])
            cropped = (max(1, round(width*x1)-round(width*x0)),
                       max(1, round(height*y1)-round(height*y0)))
            if self.canvas == 'Original size':
                size = source_size(*cropped)
            else:
                columns, ratio = int(self.settings['columns']), float(self.settings['font_ratio'])
                if not (20 <= columns <= 400 and .35 <= ratio <= 1):
                    raise ValueError('Columns: 20–400; font ratio: 0.35–1.')
                size = sharp_size(*cropped, columns, ratio)
        if size:
            self.settings['width'], self.settings['height'] = size
        return size

    def refresh(self):
        self.invalidate()
        self.valid = False
        self.warning = self.summary = self.grid = ''
        self.timing = None
        self.preview_settings = None
        try:
            self.fit_canvas()
            settings = self.get_settings()
            cols = settings.columns
            rows, _, _ = grid_geometry(settings.width, settings.height, cols, settings.font_ratio)
            self.grid = f'{cols} × {rows} chars'
            if self.source is None or self.import_job:
                self.duration = self.last_position = 0.
                return
            fmt = self.format.lower()
            self.timing = playback_timing(self.source, settings, fmt)
            self.preview_settings = settings
            self.duration = float(self.timing.duration)
            self.last_position = float(self.timing.offset(self.timing.length - 1))
            timing = export_timing(self.source, settings, fmt)
            self.valid = True
            width, height = settings.width, settings.height
            if fmt == 'mp4':
                width += width % 2
                height += height % 2
            self.summary = f'{width} × {height}'
            if fmt == 'txt':
                self.summary = self.grid
            if self.animated and fmt not in ('png', 'txt'):
                source_rate = timing.fps == rational(self.source.source_fps)
                if timing.clock is not None and self.source.variable_rate:
                    rate = 'VFR (source)'
                else:
                    note = 'constant' if self.source.variable_rate and settings.fps is None else (
                        'source estimate' if source_rate and self.video and self.source.cfr_fps is None else
                        'source' if source_rate else 'custom')
                    rate = f'{timing_number(timing.fps)} FPS ({note})'
                self.summary += f' · {rate}\n{timing.duration:.2f} s · {timing.length} frames'
            warnings = []
            if fmt != 'txt' and settings.width / cols < 8:
                warnings.append(f'{settings.width / cols:.1f} px/char. Choose Auto (sharp) or fewer columns for crisp glyphs.')
            if settings.transparent and fmt == 'gif':
                warnings.append('GIF uses hard transparency. APNG preserves soft edges.')
            if fmt == 'gif' and timing.length < timing.source.length:
                warnings.append('GIF uses 10 ms steps. Some short frames are omitted.')
            if fmt == 'mp4' and (settings.width % 2 or settings.height % 2):
                warnings.append('MP4 pads odd dimensions by 1 px.')
            if fmt == 'mp4' and self.has_audio and settings.keep_audio and settings.loop == 'Ping-pong':
                warnings.append('Ping-pong exports without audio.')
            if settings.transparent and fmt == 'mp4':
                warnings.append('MP4 renders transparency over black.')
            self.warning = ' '.join(warnings)
        except (ValueError, OSError) as error:
            self.warning = str(error)

    def reset(self):
        settings = startup_settings()
        if self.source:
            fps, seconds = source_timing(self.source)
            settings = replace(settings, seconds=seconds, fps=fps)
        self.canvas = 'Auto (sharp)'
        self.apply(settings)
        self.refresh()
        self.status = 'Default quality restored'

    def full_source(self):
        if not self.animated or self.import_job:
            return
        fps, seconds = source_timing(self.source)
        self.set_source_timing(fps, seconds)
        self.settings['loop'] = 'Repeat'
        self.seek(0)
        self.refresh()

    def request_source(self, path, settings=None, legacy=False):
        if not path or self.closing:
            return
        self.running = False
        self.status = 'Opening media…'
        self.invalidate()
        info = (path, settings, legacy)
        if self.import_job:
            self.import_cancel.set()
            self.pending_import = info
            return
        self.import_info = info
        self.import_cancel = Event()
        self.import_job = self.executor.submit(read_source, 'Media', path, self.import_cancel.is_set)
        self.refresh()

    def set_source_timing(self, fps, seconds):
        self.settings.update(start=0, seconds=timing_number(seconds),
                             fps='Source' if fps is None else timing_number(fps))
        self.exact = {'seconds': seconds, 'fps': fps}

    def accept_source(self, source, aspect, frame, has_audio):
        path, settings, legacy = self.import_info
        if self.source:
            self.source.close()
        self.source, self.aspect, self.path = source, aspect, path
        self.crop_frame = frame
        self.has_audio = has_audio
        self.image = None
        self.revision += 1
        if not self.busy:
            self.encoder = self.backend = ''
        self.source_info = source_description(source, *aspect)
        self.position = 0.
        self.formats = MEDIA_FORMATS if self.animated else ('PNG', 'TXT')
        self.format = ('MP4' if self.video else 'APNG' if self.animated and source.animation.format == 'PNG'
                       else 'GIF' if self.animated else 'PNG')
        fps, seconds = source_timing(source)
        if settings is None:
            self.settings['crop'] = ''
            self.set_source_timing(fps, seconds)
        else:
            if legacy and self.video and source.cfr_fps and settings.start == 0:
                nominal = source.nominal_fps
                if (settings.fps == round(min(120, max(1, nominal)), 6)
                        and settings.seconds == min(3600, max(.01, source.count / nominal))):
                    settings = replace(settings, fps=fps, seconds=seconds)
            self.canvas = 'Custom'
            self.apply(settings)
        self.refresh()
        if self.animated and not self.video and not self.valid and self.timing is not None:
            self.format = 'MP4'
            self.refresh()
        self.status = 'Source loaded'

    def seek(self, position):
        self.running = False
        self.position = min(self.last_position, max(0., position))
        self.invalidate()

    def toggle(self):
        if not self.animated or not self.timing:
            return
        self.running = not self.running
        self.t0 = monotonic() - self.position

    def poll(self):
        """Retire completed jobs and request at most one new preview."""
        if self.preview_job and self.preview_job.done():
            job, self.preview_job = self.preview_job, None
            if self.job_key[0] == self.generation:
                try:
                    self.image, self.crop_frame = job.result()
                    self.revision += 1
                except InterruptedError:
                    pass
                except Exception as error:
                    if not self.busy:
                        self.status = str(error)
        if self.import_job and self.import_job.done():
            job, self.import_job = self.import_job, None
            if self.pending_import:
                _discard_import(job)
                info, self.pending_import = self.pending_import, None
                self.request_source(*info)
            else:
                result = None
                try:
                    result = job.result()
                    self.accept_source(*result)
                except Exception as error:
                    if result is not None and self.source is not result[0]:
                        try:
                            result[0].close()
                        except Exception:
                            log.warning('Failed to close rejected source', exc_info=True)
                    self.refresh()
                    self.status = f'Import failed: {error}'
        if self.timing and not self.import_job:
            if self.running:
                self.position = (monotonic() - self.t0) % self.duration
            else:
                self.position = min(self.position, self.last_position)
            index = self.timing.index(self.position)
            key = (self.generation, index)
            if not self.preview_job and self.last_request != key:
                self.job_key = self.last_request = key
                self.preview_cancel = Event()
                self.preview_job = self.executor.submit(
                    self.renderer.render_preview, self.source, self.preview_settings,
                    self.timing.source_time(index), self.mode, 'Fit' if self.zoom == 'Fit' else '100%',
                    self.viewport if self.zoom == 'Fit' else None, self.preview_cancel.is_set, '#18181b',
                )

    def start_export(self, path=None, copy=False):
        if self.busy or self.source is None or self.import_job:
            return
        settings = self.get_settings()
        timing = self.timing
        if not copy and not self.valid:
            return
        if copy and timing is None:
            return
        position, kind, source_path, fmt = self.position, self.kind, self.path, self.format.lower()
        self.running = False
        self.export_cancel.clear()
        self.busy, self.fraction = True, -1.
        self.progress_text = self.encoder = ''
        self.backend = 'CPU'
        self.export_started = monotonic()
        self.status = 'Copying ASCII…' if copy else 'Exporting…'

        def work():
            try:
                if copy:
                    source = Source(kind, source_path, cancel=self.export_cancel.is_set)
                    try:
                        text = Renderer(settings).text(source.frame(timing.source_time(timing.index(position))))
                    finally:
                        source.close()
                    if self.export_cancel.is_set():
                        raise InterruptedError
                    self.messages.put(('copy', text))
                else:
                    out = export(path, kind, source_path, settings, fmt,
                                 lambda a, b: self.messages.put(('progress', (a, b))),
                                 self.export_cancel.is_set, position,
                                 lambda text: self.messages.put(('phase', text)))
                    self.messages.put(('done', f'Saved {out.name} · {out.stat().st_size / 1048576:.2f} MiB'))
            except InterruptedError:
                self.messages.put(('cancel', 'Operation cancelled'))
            except Exception as error:
                action = 'copy ASCII' if copy else 'export'
                self.messages.put(('error', f'Could not {action}: {error}'))

        self.worker = Thread(target=work, name='export')
        self.worker.start()

    def request_cancel(self):
        self.export_cancel.set()
        if self.busy:
            self.status = 'Cancelling…'

    def poll_export(self):
        latest = None
        copy = None
        while True:
            try:
                kind, content = self.messages.get_nowait()
            except Empty:
                break
            if kind == 'progress':
                latest = content
                if not content[0]:
                    self.export_started = monotonic()
            elif kind == 'phase':
                if not self.export_cancel.is_set():
                    self.status = content
                if content.startswith(('Encoding with ', 'Encoded with ')):
                    self.encoder = content.split(' with ', 1)[1]
                elif content.startswith('ASCII rendering: '):
                    self.backend = content.split(': ', 1)[1]
                elif content.startswith('Hardware encoding failed'):
                    self.encoder = ''
            else:
                self.busy = False
                self.status = 'ASCII copied' if kind == 'copy' else content
                self.fraction = -1.
                self.progress_text = ''
                if kind == 'copy':
                    copy = content
                if kind != 'done':
                    self.encoder = ''
                self.backend = ''
        if latest and self.busy:
            done, total = latest
            elapsed = monotonic() - self.export_started
            self.fraction = done / total
            self.progress_text = f'{done} / {total} frames'
            if elapsed >= 1 and 2 <= done < total:
                speed = done / elapsed
                self.progress_text += f' · {speed:.1f} FPS · ~{math.ceil((total - done) / speed)} s left'
        return copy

    def close(self):
        self.closing = True
        self.request_cancel()
        self.import_cancel.set()
        self.preview_cancel.set()
        self.executor.shutdown(wait=False, cancel_futures=True)

    def finish_close(self):
        if self.worker and self.worker.is_alive():
            return False
        if any(job and not job.done() for job in (self.import_job, self.preview_job)):
            return False
        if self.source:
            self.source.close()
            self.source = None
        if self.import_job:
            _discard_import(self.import_job)
            self.import_job = None
        return True
