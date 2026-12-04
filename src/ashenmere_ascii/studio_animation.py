"""Indexed animation metadata, bounded decoding and streaming GIF/APNG output."""
from array import array
from collections import OrderedDict
from contextlib import closing
from decimal import Decimal, localcontext
from fractions import Fraction
from io import BytesIO
from itertools import count
from math import lcm
from shutil import disk_usage
from struct import Struct, pack, unpack
from zlib import crc32

from PIL import Image, GifImagePlugin

from .studio_vfr import VideoClock

PNG = b'\x89PNG\r\n\x1a\n'
MIB = 1 << 20
CLOCK_SCALE = 600_000_000
FRAME = Struct('>QQ4IBBI')
MAX_FRAMES = 432_000
MAX_WORKING_BYTES = 384 * MIB
PREVIEW_CACHE_BYTES = 24 * MIB


def check_cancel(cancel):
    if cancel():
        raise InterruptedError('Export or animation decode cancelled.')


def canvas_budget(pixels, working_bytes):
    if working_bytes > MAX_WORKING_BYTES or pixels > 4096 * 2160:
        raise ValueError('Animation frame exceeds the working memory limit. Reduce the canvas size.')


def read_exact(fp, length):
    data = fp.read(length)
    if len(data) != length:
        raise ValueError('Truncated animated image.')
    return data


def chunks(fp, cancel):
    while True:
        check_cancel(cancel)
        length, tag = unpack('>I4s', read_exact(fp, 8))
        if length > 0x7fffffff:
            raise ValueError('Invalid PNG chunk length.')
        start = fp.tell()
        yield tag, length
        fp.seek(start + length + 4)
        if tag == b'IEND':
            return


def chunk(fp, tag, data):
    fp.write(pack('>I', len(data)))
    fp.write(tag)
    fp.write(data)
    fp.write(pack('>I', crc32(data, crc32(tag))))


def gif_delays(fp, size, cancel):
    header = read_exact(fp, 13)
    if header[10] & 128:
        fp.seek(3 << (1 + (header[10] & 7)), 1)
    delay = 100
    while True:
        check_cancel(cancel)
        marker = read_exact(fp, 1)
        if marker in (b';', b'\0'):
            return
        if marker == b'!':
            label = read_exact(fp, 1)
            if label == b'\xf9':
                block = read_exact(fp, 6)
                if block[0] != 4 or block[-1]:
                    raise ValueError('Invalid GIF frame control.')
                delay = max(10, 10*int.from_bytes(block[2:4], 'little'))
                continue
            if label == b'\x01':
                delay = 100
        elif marker == b',':
            x, y, w, h, flags = unpack('<4HB', read_exact(fp, 9))
            if not w or not h or x+w > size[0] or y+h > size[1]:
                raise ValueError('GIF frame lies outside the canvas.')
            if flags & 128:
                fp.seek(3 << (1 + (flags & 7)), 1)
            fp.seek(1, 1)
            yield delay, 1000
            delay = 100
        else:
            raise ValueError('Invalid GIF block.')
        while length := read_exact(fp, 1)[0]:
            fp.seek(length, 1)
            check_cancel(cancel)


class ApngReader:
    def __init__(self, fp, size, cancel):
        self.fp, self.size, self.cancel = fp, size, cancel
        self.index = -1
        self.canvas = None
        self.frames = bytearray()
        self.palette = {}
        self.anchor = 0

    def delays(self):
        fp = self.fp
        fp.seek(len(PNG))
        declared = None
        sequence = 0
        start = box = ops = delay = None
        has_data = saw_idat = False
        frame_data = None
        for tag, length in chunks(fp, self.cancel):
            position = fp.tell() - 8
            if tag in (b'fcTL', b'IEND') and start is not None:
                if not has_data:
                    raise ValueError('APNG frame has no image data.')
                self.frames.extend(FRAME.pack(start, position, *box, *ops, self.anchor))
                yield delay
                start = box = ops = delay = None
            if tag == b'IHDR' and length == 13:
                self.header = read_exact(fp, length)[8:]
            elif tag in (b'PLTE', b'tRNS') and length <= 768 and not saw_idat:
                self.palette[tag] = read_exact(fp, length)
            elif tag == b'acTL' and length == 8:
                declared, _ = unpack('>II', read_exact(fp, length))
            elif tag == b'fcTL' and length == 26:
                seq, w, h, x, y, num, den, dispose, blend = unpack('>5I2H2B', read_exact(fp, length))
                if (seq != sequence or not w or not h or x+w > self.size[0] or y+h > self.size[1]
                        or dispose > 2 or blend > 1 or (not saw_idat and (x or y or (w,h) != self.size))):
                    raise ValueError('Invalid APNG frame control.')
                sequence += 1
                box = (x, y, x+w, y+h)
                if not self.frames and dispose == 2:
                    dispose = 1
                if (w,h) == self.size and blend == 0 and dispose != 2:
                    self.anchor = len(self.frames)//FRAME.size
                ops = (dispose, blend)
                delay = (num, den or 100) if num else (1, 100)
                start = fp.tell() + 4
                has_data = False
                frame_data = b'fdAT' if saw_idat else b'IDAT'
            elif tag == b'IDAT':
                if start is not None and frame_data != b'IDAT':
                    raise ValueError('Invalid APNG default image placement.')
                saw_idat = True
                has_data = True
            elif tag == b'fdAT':
                if (length < 4 or start is None or frame_data != b'fdAT'
                        or unpack('>I', read_exact(fp, 4))[0] != sequence):
                    raise ValueError('Invalid APNG frame data.')
                sequence += 1
                has_data = True
        if not saw_idat or len(self.frames)//FRAME.size != declared or not self.frames:
            raise ValueError('APNG frame count does not match its header.')

    def patch(self, start, end, size, cancel):
        self.fp.seek(start)
        with BytesIO() as png:
            png.write(PNG)
            chunk(png, b'IHDR', pack('>II', *size) + self.header)
            for tag, data in self.palette.items():
                chunk(png, tag, data)
            for tag, length in chunks(self.fp, cancel):
                if self.fp.tell()-8 >= end:
                    break
                if tag in (b'IDAT', b'fdAT'):
                    skip = 4 if tag == b'fdAT' else 0
                    checksum = crc32(read_exact(self.fp, skip), crc32(tag))
                    remaining = length-skip
                    # Split source chunks so a large chunk never becomes a single allocation.
                    while remaining:
                        check_cancel(cancel)
                        size = min(remaining, MIB)
                        if png.tell() + size > self.size[0]*self.size[1]*9 + MIB:
                            raise ValueError('APNG frame exceeds the compressed data limit.')
                        data = read_exact(self.fp, size)
                        checksum = crc32(data, checksum)
                        chunk(png, b'IDAT', data)
                        remaining -= size
                    if checksum != unpack('>I', read_exact(self.fp, 4))[0]:
                        raise ValueError('Invalid APNG image data checksum.')
            chunk(png, b'IEND', b'')
            png.seek(0)
            with Image.open(png) as im:
                return im.convert('RGBA')

    def read(self, index, convert, cancel, first, remember):
        anchor = FRAME.unpack_from(self.frames, index*FRAME.size)[-1]
        if index <= self.index or self.index < anchor:
            self.canvas = Image.new('RGBA', self.size)
            self.index = anchor-1
        while self.index < index:
            check_cancel(cancel)
            start,end,x,y,right,bottom,dispose,blend,_ = FRAME.unpack_from(self.frames,(self.index+1)*FRAME.size)
            box = (x,y,right,bottom)
            with closing(self.patch(start, end, (right-x, bottom-y), cancel)) as patch:
                previous = self.canvas.crop(box) if dispose == 2 else None
                if blend:
                    self.canvas.alpha_composite(patch, (x,y))
                else:
                    self.canvas.paste(patch, (x,y))
                if self.index+1>=first:
                    rgb = convert(self.canvas)
                    if remember is not None:
                        remember(self.index+1,rgb)
                if dispose == 1:
                    self.canvas.paste(0, box)
                elif previous is not None:
                    self.canvas.paste(previous, box)
                    previous.close()
            self.index += 1
        return rgb


class AnimationReader:
    def __init__(self, path, im, cancel):
        self.size = im.size
        pixels = im.width * im.height
        canvas_budget(pixels, 32*pixels)
        self.path, self.format, self.cancel = path, im.format, cancel
        self.fp = self.decoder = self.apng = self.rgb = None
        self.index = -1
        self.preview_cache = OrderedDict()
        self.preview_bytes = 0
        self.history = min(32, max(1, PREVIEW_CACHE_BYTES//(pixels*3)))
        try:
            self.fp = path.open('rb')
            if self.format == 'PNG':
                self.apng = ApngReader(self.fp, self.size, cancel)
                delays = self.apng.delays()
            elif self.format == 'GIF':
                delays = gif_delays(self.fp, self.size, cancel)
            else:
                delays = self.pillow_delays(im)
            numerators, denominators = array('I'), array('I')
            scale = 1
            for num, den in delays:
                if len(numerators) == MAX_FRAMES:
                    raise ValueError('Animation has too many frames.')
                numerators.append(num)
                denominators.append(den)
                if scale <= CLOCK_SCALE:
                    scale = lcm(scale, den)
            if not numerators:
                raise ValueError('Animation has no frames.')
            pts = array('q')
            with localcontext() as ctx:
                ctx.prec = 32
                total = Decimal(0)
                scale = min(scale, CLOCK_SCALE)
                for num, den in zip(numerators, denominators):
                    check_cancel(cancel)
                    pts.append(round(total))
                    total += Decimal(num*scale) / den
            self.clock = VideoClock(0, Fraction(1, scale), pts, round(total), False)
            if self.apng is None:
                self.fp.close()
                self.fp = None
        except BaseException:
            self.close()
            raise

    def pillow_delays(self, im):
        for i in range(im.n_frames):
            check_cancel(self.cancel)
            im.seek(i)
            im.load()
            yield max(10, int(im.info.get('duration', 100))), 1000

    def remember(self, index, rgb):
        previous = self.preview_cache.pop(index,None)
        if previous is not None:
            self.preview_bytes -= previous.nbytes
        self.preview_cache[index] = rgb
        self.preview_bytes += rgb.nbytes
        while self.preview_bytes>PREVIEW_CACHE_BYTES or len(self.preview_cache)>self.history:
            _, old = self.preview_cache.popitem(last=False)
            self.preview_bytes -= old.nbytes

    def read(self, index, convert, cancel, preview):
        if preview and index in self.preview_cache:
            self.preview_cache.move_to_end(index)
            return self.preview_cache[index]
        if index != self.index:
            first = max(0,index-self.history+1) if preview else index
            if self.apng is not None:
                rgb = self.apng.read(index,convert,cancel,first,self.remember if preview else None)
            else:
                if self.decoder is None:
                    self.decoder = Image.open(self.path)
                if index < self.decoder.tell():
                    self.decoder.seek(0)
                for i in range(self.decoder.tell(), index+1):
                    check_cancel(cancel)
                    self.decoder.seek(i)
                    if i>=first:
                        rgb = convert(self.decoder)
                        if preview:
                            self.remember(i,rgb)
            self.rgb, self.index = rgb, index
        elif preview:
            self.remember(index,self.rgb)
        return self.rgb

    def close(self):
        self.preview_cache.clear()
        if self.decoder is not None:
            self.decoder.close()
        if self.fp is not None:
            self.fp.close()
        if self.apng is not None and self.apng.canvas is not None:
            self.apng.canvas.close()


def require_space(path, next_bytes):
    if disk_usage(path).free < next_bytes + 64*MIB:
        raise ValueError('Insufficient disk space to finish animation export safely.')


def write_animation(path, fmt, timing, render, settings, palette, progress, cancel):
    gif = fmt == 'gif'
    width, height = settings.width, settings.height
    max_frame = 5*width*height + MIB
    sequences = count()
    # The reverse leg can reuse compressed data directly from the output file.
    reverse = timing.loop == 'Ping-pong' and timing.source.length > timing.source.count
    starts = array('Q',[0])*timing.count
    ends = array('Q',[0])*timing.count

    def gif_frame(index):
        with closing(render(index)) as image:
            return palette(image)

    def png_frame(fp, index, first):
        with closing(render(index)) as image, BytesIO() as png:
            image.save(png, format='PNG')
            png.seek(len(PNG))
            for tag, length in chunks(png, cancel):
                if tag == b'IDAT':
                    data = read_exact(png, length)
                    if first:
                        chunk(fp, b'IDAT', data)
                    else:
                        chunk(fp, b'fdAT', pack('>I', next(sequences)) + data)

    with path.open('w+b') as fp:
        for j, i in enumerate(timing.order()):
            check_cancel(cancel)
            require_space(path.parent, max_frame)
            delay = timing.delay(j)
            reuse = ends[i] != 0
            if j == 0 and not gif:
                fp.write(PNG)
                chunk(fp, b'IHDR', pack('>IIBBBBB', width,height,8,6 if settings.transparent else 2,0,0,0))
                chunk(fp, b'acTL', pack('>II', timing.length, 0))
            if j == 0 and gif:
                first_gif = gif_frame(i)
                options = dict(loop=0, optimize=False)
                if settings.transparent:
                    options.update(background=255, transparency=255)
                fp.writelines(GifImagePlugin.getheader(first_gif, info=options)[0])
            if gif:
                transparency = int(settings.transparent)
                fp.write(b'!\xf9\x04' + pack('<BHBB', (2 if transparency else 1)*4+transparency,
                                                 round(delay*100), 255 if transparency else 0, 0))
            else:
                chunk(fp, b'fcTL', pack('>5I2H2B', next(sequences),width,height,0,0,
                                        delay.numerator,delay.denominator,0,0))
            start = fp.tell()
            if reuse:
                position, end = starts[i], ends[i]
                while position < end:
                    check_cancel(cancel)
                    fp.seek(position)
                    if gif:
                        data = read_exact(fp, min(MIB, end-position))
                    else:
                        length, tag = unpack('>I4s', read_exact(fp, 8))
                        assert tag in (b'IDAT', b'fdAT')
                        fp.seek(4 if tag == b'fdAT' else 0, 1)
                        data = read_exact(fp, length-(4 if tag == b'fdAT' else 0))
                    position = fp.tell() + (0 if gif else 4)
                    fp.seek(0, 2)
                    if gif:
                        fp.write(data)
                    else:
                        chunk(fp, b'fdAT', pack('>I', next(sequences)) + data)
            else:
                if gif:
                    with closing(first_gif if j == 0 else gif_frame(i)) as indexed:
                        fp.writelines(GifImagePlugin.getdata(indexed, include_color_table=True, optimize=False))
                else:
                    png_frame(fp, i, j == 0)
                if reverse or (j+1 < timing.length and timing.indices[j+1] == i):
                    starts[i], ends[i] = start, fp.tell()
            progress(j+1, timing.length)
        check_cancel(cancel)
        if gif:
            fp.write(b';')
        else:
            chunk(fp, b'IEND', b'')
