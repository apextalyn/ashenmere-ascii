// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later
#include <errno.h>
#include <math.h>
#include <string.h>
#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libavutil/common.h>
#include <libavutil/display.h>
#include <libavutil/mem.h>
#include <libavutil/opt.h>
#include <libswresample/swresample.h>
#include <libswscale/swscale.h>

#define TRY(call) do { int rc = (call); if (rc < 0) return rc; } while (0)
typedef int (*Cancelled)(void *);

typedef struct {
    AVFormatContext *in;
    AVCodecContext *codec;
    AVStream *stream;
    AVFrame *frame;
    AVPacket *packet;
} Decoder;

static int checkpoint(AVFormatContext *fmt)
{
    AVIOInterruptCB cb = fmt->interrupt_callback;
    return cb.callback(cb.opaque) ? AVERROR_EXIT : 0;
}

static AVStream *track(AVFormatContext *in, enum AVMediaType type)
{
    for (unsigned i = 0; i < in->nb_streams; i++) {
        AVStream *s = in->streams[i];
        if (s->codecpar->codec_type == type && !(s->disposition & AV_DISPOSITION_ATTACHED_PIC))
            return s;
    }
    return NULL;
}

static void close_decoder(Decoder *d)
{
    av_packet_free(&d->packet);
    av_frame_free(&d->frame);
    avcodec_free_context(&d->codec);
    avformat_close_input(&d->in);
}

static int open_decoder(Decoder *d, const char *path, enum AVMediaType type, AVIOInterruptCB cb)
{
    d->in = avformat_alloc_context();
    if (!d->in) return AVERROR(ENOMEM);
    d->in->interrupt_callback = cb;
    d->in->max_streams = 128;
    d->in->protocol_whitelist = av_strdup("file");
    if (!d->in->protocol_whitelist) return AVERROR(ENOMEM);
    TRY(avformat_open_input(&d->in, path, NULL, NULL));
    TRY(avformat_find_stream_info(d->in, NULL));
    d->stream = track(d->in, type);
    if (!d->stream) return AVERROR_STREAM_NOT_FOUND;
    if (d->stream->time_base.num <= 0 || d->stream->time_base.den <= 0)
        return AVERROR_INVALIDDATA;
    const AVCodec *codec = avcodec_find_decoder(d->stream->codecpar->codec_id);
    if (!codec) return AVERROR_DECODER_NOT_FOUND;
    d->codec = avcodec_alloc_context3(codec);
    d->frame = av_frame_alloc();
    d->packet = av_packet_alloc();
    if (!d->codec || !d->frame || !d->packet) return AVERROR(ENOMEM);
    TRY(avcodec_parameters_to_context(d->codec, d->stream->codecpar));
    d->codec->pkt_timebase = d->stream->time_base;
    d->codec->max_pixels = 8192 * 4320;
    d->codec->thread_count = 2;
    d->codec->err_recognition = AV_EF_EXPLODE;
    return avcodec_open2(d->codec, codec, NULL);
}

// Both packet and frame readers return 1 for data, 0 for EOF, or a negative FFmpeg error.
static int next_packet(Decoder *d)
{
    for (;;) {
        TRY(checkpoint(d->in));
        av_packet_unref(d->packet);
        int ret = av_read_frame(d->in, d->packet);
        if (ret == AVERROR_EOF) {
            if (d->in->pb && d->in->pb->error < 0 && d->in->pb->error != AVERROR_EOF)
                return d->in->pb->error;
            return 0;
        }
        if (ret < 0) return ret;
        if (d->packet->stream_index != d->stream->index) continue;
        // A short final packet may be returned successfully, including on AAC passthrough.
        if (d->packet->flags & AV_PKT_FLAG_CORRUPT) return AVERROR_INVALIDDATA;
        if (d->packet->size > 0) return 1;
    }
}

static int receive_frame(Decoder *d)
{
    int ret = avcodec_receive_frame(d->codec, d->frame);
    if (!ret && ((d->frame->flags & AV_FRAME_FLAG_CORRUPT) || d->frame->decode_error_flags))
        return AVERROR_INVALIDDATA;
    return ret;
}

static int next_frame(Decoder *d)
{
    for (;;) {
        TRY(checkpoint(d->in));
        int ret = receive_frame(d);
        if (!ret) return 1;
        if (ret == AVERROR_EOF) return 0;
        if (ret != AVERROR(EAGAIN)) return ret;
        int got = next_packet(d);
        if (got < 0) return got;
        TRY(avcodec_send_packet(d->codec, got ? d->packet : NULL));
    }
}

typedef struct {
    Decoder video;
    SwsContext *sws;
    AVFrame *rgb;
} Reader;

typedef struct {
    int64_t start, duration, count;
    int num, den, fps_num, fps_den, avi, has_audio, matroska;
} Info;

typedef struct {
    int64_t pts, duration;
    int width, height, turn;
} Frame;

int ashen_reader_open(Reader **handle, const char *path, Cancelled cancel, void *flag, Info *info)
{
    Reader *r = *handle = av_mallocz(sizeof(*r));
    if (!r) return AVERROR(ENOMEM);
    TRY(open_decoder(&r->video, path, AVMEDIA_TYPE_VIDEO, (AVIOInterruptCB){cancel, flag}));
    AVStream *stream = r->video.stream;
    AVFormatContext *in = r->video.in;
    AVRational rate = stream->avg_frame_rate;
    if (rate.num <= 0 || rate.den <= 0) rate = av_guess_frame_rate(in, stream, NULL);
    *info = (Info){stream->start_time, stream->duration, stream->nb_frames,
                   stream->time_base.num, stream->time_base.den, rate.num, rate.den,
                   !strcmp(in->iformat->name, "avi"), track(in, AVMEDIA_TYPE_AUDIO) != NULL,
                   !strncmp(in->iformat->name, "matroska", 8)};
    r->sws = sws_alloc_context();
    r->rgb = av_frame_alloc();
    return r->sws && r->rgb ? 0 : AVERROR(ENOMEM);
}

void ashen_reader_close(Reader *r)
{
    if (!r) return;
    close_decoder(&r->video);
    sws_free_context(&r->sws);
    av_frame_free(&r->rgb);
    av_free(r);
}

// MOV samples can be in decode order. Use a separate input so a rejected
// candidate never disturbs the decoder or its first verified frame.
int ashen_reader_index(Reader *r, int64_t *pts, size_t count, int64_t *tail)
{
    Decoder *v = &r->video;
    enum AVCodecID id = v->stream->codecpar->codec_id;
    if ((id != AV_CODEC_ID_H264 && id != AV_CODEC_ID_HEVC) ||
        strncmp(v->in->iformat->name, "mov", 3)) return 0;
    Decoder scan = {0};
    scan.in = avformat_alloc_context();
    if (!scan.in) return AVERROR(ENOMEM);
    scan.in->max_streams = v->in->max_streams;
    scan.in->interrupt_callback = v->in->interrupt_callback;
    scan.in->protocol_whitelist = av_strdup("file");
    scan.packet = av_packet_alloc();
    int result = 0;
    if (!scan.in->protocol_whitelist || !scan.packet) {
        result = AVERROR(ENOMEM);
        goto done;
    }
    if (avformat_open_input(&scan.in, v->in->url, NULL, NULL) < 0) goto done;
    scan.stream = track(scan.in, AVMEDIA_TYPE_VIDEO);
    if (!scan.stream || scan.stream->index != v->stream->index ||
        scan.stream->codecpar->codec_id != id ||
        av_cmp_q(scan.stream->time_base, v->stream->time_base)) goto done;

    int64_t last = AV_NOPTS_VALUE;
    size_t i = 0;
    while (1) {
        int got = next_packet(&scan);
        if (got <= 0) {
            result = got < 0 ? got : i == count;
            break;
        }
        AVPacket *p = scan.packet;
        if (i == count || p->pts == AV_NOPTS_VALUE || p->duration <= 0 ||
            (p->flags & AV_PKT_FLAG_DISCARD)) break;
        pts[i++] = p->pts;
        if (p->pts > last) {
            last = p->pts;
            *tail = p->duration;
        }
    }
done:
    close_decoder(&scan);
    return result;
}

int ashen_reader_seek(Reader *r, int64_t pts)
{
    Decoder *d = &r->video;
    TRY(checkpoint(d->in));
    TRY(av_seek_frame(d->in, d->stream->index, pts, AVSEEK_FLAG_BACKWARD));
    avcodec_flush_buffers(d->codec);
    return 0;
}

static int orientation(const Decoder *d)
{
    const AVCodecParameters *par = d->stream->codecpar;
    const AVPacketSideData *side = av_packet_side_data_get(par->coded_side_data,
        par->nb_coded_side_data, AV_PKT_DATA_DISPLAYMATRIX);
    const AVFrameSideData *frame = av_frame_get_side_data(d->frame, AV_FRAME_DATA_DISPLAYMATRIX);
    if (!frame && !side) return 0;
    if ((frame ? frame->size : side->size) < 9 * sizeof(int32_t)) return AVERROR_INVALIDDATA;
    int32_t matrix[9];
    memcpy(matrix, frame ? frame->data : side->data, sizeof matrix);
    double det = (double)matrix[0] * matrix[4] - (double)matrix[1] * matrix[3];
    if (det == 0) return AVERROR_INVALIDDATA;
    // Remove the horizontal display flip before extracting the rotation.
    if (det < 0) {
        if (matrix[0] == INT32_MIN || matrix[3] == INT32_MIN) return AVERROR_INVALIDDATA;
        matrix[0] = -matrix[0];
        matrix[3] = -matrix[3];
    }
    double angle = av_display_rotation_get(matrix);
    if (!isfinite(angle) || fabs(angle - round(angle / 90) * 90) > 0.01)
        return AVERROR(ENOSYS);
    return ((int)round(angle / 90) + 4) % 4 + (det < 0 ? 4 : 0);
}

int ashen_reader_next(Reader *r, Frame *f)
{
    int ret = next_frame(&r->video);
    if (ret <= 0) return ret;
    AVFrame *frame = r->video.frame;
    int turn = orientation(&r->video);
    if (turn < 0) return turn;
    AVRational sar = av_guess_sample_aspect_ratio(r->video.in, r->video.stream, frame);
    int64_t width = frame->width;
    if (sar.num > 0 && sar.den > 0 && sar.num != sar.den)
        width = av_rescale(width, sar.num, sar.den);
    if (width < 1 || width > 8192 || frame->height > 8192 || width * frame->height > 8192 * 4320)
        return AVERROR_INVALIDDATA;
    *f = (Frame){frame->best_effort_timestamp, frame->duration, (int)width, frame->height, turn};
    return 1;
}

int ashen_reader_rgb(Reader *r, const Frame *f, uint8_t *pixels, size_t capacity)
{
    size_t bytes = (size_t)f->width * f->height * 3;
    if (capacity < bytes + AV_INPUT_BUFFER_PADDING_SIZE) return AVERROR(EINVAL);
    AVFrame *rgb = r->rgb;
    rgb->width = f->width;
    rgb->height = f->height;
    rgb->format = AV_PIX_FMT_RGB24;
    // The Rust buffer is borrowed only for this synchronous scale operation.
    rgb->data[0] = pixels;
    rgb->linesize[0] = 3 * f->width;
    r->sws->threads = bytes >= 3 * 1280 * 720 ? 4 : 1;
    int ret = sws_scale_frame(r->sws, rgb, r->video.frame);
    rgb->data[0] = NULL;
    return ret;
}

typedef struct {
    Decoder source;
    AVCodecContext *encoder;
    AVStream *track;
    SwrContext *swr;
    AVFrame *converted, *block;
    int64_t start, cursor, next_pts;
    int done;
} Audio;

typedef struct {
    AVFormatContext *out;
    AVCodecContext *encoder;
    AVStream *video;
    AVPacket *compressed;
    SwsContext *sws;
    AVFrame *rgb, *yuv;
    Audio audio;
    int width, height, frames, packets;
    int nvenc, nvenc_failed;
    int64_t next_pts;
} Writer;

static void close_audio(Audio *a)
{
    close_decoder(&a->source);
    swr_free(&a->swr);
    av_frame_free(&a->converted);
    av_frame_free(&a->block);
    avcodec_free_context(&a->encoder);
}

void ashen_writer_close(Writer *w)
{
    if (!w) return;
    close_audio(&w->audio);
    av_packet_free(&w->compressed);
    av_frame_free(&w->rgb);
    av_frame_free(&w->yuv);
    avcodec_free_context(&w->encoder);
    sws_free_context(&w->sws);
    if (w->out) {
        avio_closep(&w->out->pb);
        avformat_free_context(w->out);
    }
    av_free(w);
}

// Only failures from the selected video codec can trigger a complete software retry.
static int codec_status(Writer *w, AVCodecContext *encoder, int code)
{
    if (code < 0 && code != AVERROR_EXIT && code != AVERROR(ENOMEM) && w->nvenc && encoder == w->encoder)
        w->nvenc_failed = 1;
    return code;
}

int ashen_writer_nvenc_failed(const Writer *w)
{
    return w && w->nvenc_failed;
}

static int encode(Writer *w, AVCodecContext *encoder, AVStream *stream, AVFrame *frame)
{
    TRY(checkpoint(w->out));
    TRY(codec_status(w, encoder, avcodec_send_frame(encoder, frame)));
    for (;;) {
        AVPacket *p = w->compressed;
        int ret = avcodec_receive_packet(encoder, p);
        if (ret == AVERROR(EAGAIN) || ret == AVERROR_EOF) return 0;
        TRY(codec_status(w, encoder, ret));
        if (p->pts == AV_NOPTS_VALUE || p->dts != p->pts || p->duration <= 0 ||
            (stream == w->video && p->pts != w->next_pts))
            return codec_status(w, encoder, AVERROR_INVALIDDATA);
        if (stream == w->video) w->next_pts = av_sat_add64(p->pts, p->duration);
        av_packet_rescale_ts(p, encoder->time_base, stream->time_base);
        p->stream_index = stream->index;
        TRY(av_interleaved_write_frame(w->out, p));
        if (stream == w->video) w->packets++;
    }
}

static int prepare_pcm(Audio *a, int rate, int64_t num, int64_t den)
{
    Decoder *d = &a->source;
    a->converted = av_frame_alloc();
    a->block = av_frame_alloc();
    a->swr = swr_alloc();
    if (!a->converted || !a->block || !a->swr) return AVERROR(ENOMEM);
    a->start = av_rescale(num, rate, den);
    if (a->start == AV_NOPTS_VALUE) return AVERROR_INVALIDDATA;
    a->next_pts = AV_NOPTS_VALUE;
    a->block->sample_rate = rate;
    // Leave one second of codec preroll when seeking into a long recording.
    if (a->start > 2 * rate) {
        int64_t target = av_rescale_q(a->start - rate, (AVRational){1,rate}, d->stream->time_base);
        TRY(av_seek_frame(d->in, d->stream->index, target, AVSEEK_FLAG_BACKWARD));
        avcodec_flush_buffers(d->codec);
    }
    return 0;
}

static int open_audio(Writer *w, const char *path, int64_t start_num, int64_t start_den)
{
    Audio *a = &w->audio;
    Decoder *d = &a->source;
    TRY(open_decoder(d, path, AVMEDIA_TYPE_AUDIO, w->out->interrupt_callback));
    if (d->codec->sample_rate <= 0 || d->codec->ch_layout.nb_channels < 1 ||
        d->codec->ch_layout.nb_channels > 8) return AVERROR_INVALIDDATA;
    a->track = avformat_new_stream(w->out, NULL);
    if (!a->track) return AVERROR(ENOMEM);

    // Keep an untrimmed MP4 AAC track bit-exact. Other sources and cuts use the sample clock.
    AVStream *video = track(d->in, AVMEDIA_TYPE_VIDEO);
    if (d->codec->codec_id == AV_CODEC_ID_AAC && d->stream->codecpar->extradata_size &&
        !strncmp(d->in->iformat->name, "mov", 3) && video && video->start_time != AV_NOPTS_VALUE &&
        video->time_base.num > 0 && video->time_base.den > 0 &&
        av_rescale(start_num, d->codec->sample_rate, start_den) ==
        av_rescale_q(video->start_time, video->time_base, (AVRational){1,d->codec->sample_rate})) {
        TRY(avcodec_parameters_copy(a->track->codecpar, d->stream->codecpar));
        a->track->codecpar->codec_tag = 0;
        a->track->time_base = d->stream->time_base;
        a->start = av_rescale_q(video->start_time, video->time_base, d->stream->time_base);
        return 0;
    }

    const AVCodec *codec = avcodec_find_encoder(AV_CODEC_ID_AAC);
    if (!codec) return AVERROR_ENCODER_NOT_FOUND;
    AVCodecContext *e = a->encoder = avcodec_alloc_context3(codec);
    if (!e) return AVERROR(ENOMEM);
    const int *rates = NULL;
    TRY(avcodec_get_supported_config(NULL, codec, AV_CODEC_CONFIG_SAMPLE_RATE,
                                     0, (const void **)&rates, NULL));
    int rate = d->codec->sample_rate;
    e->sample_rate = rates ? rates[0] : rate;
    for (int i = 0; rates && rates[i]; i++)
        if (abs(rates[i] - rate) < abs(e->sample_rate - rate)) e->sample_rate = rates[i];
    if (d->codec->ch_layout.order == AV_CHANNEL_ORDER_UNSPEC)
        av_channel_layout_default(&e->ch_layout, d->codec->ch_layout.nb_channels);
    else
        TRY(av_channel_layout_copy(&e->ch_layout, &d->codec->ch_layout));
    e->flags |= AV_CODEC_FLAG_GLOBAL_HEADER;
    e->sample_fmt = AV_SAMPLE_FMT_FLTP;
    e->bit_rate = 192000;
    e->time_base = (AVRational){1, e->sample_rate};
    TRY(avcodec_open2(e, codec, NULL));
    a->track->time_base = e->time_base;
    TRY(avcodec_parameters_from_context(a->track->codecpar, e));
    TRY(prepare_pcm(a, e->sample_rate, start_num, start_den));
    a->cursor = AV_NOPTS_VALUE;
    a->block->format = e->sample_fmt;
    a->block->nb_samples = e->frame_size;
    TRY(av_channel_layout_copy(&a->block->ch_layout, &e->ch_layout));
    return av_frame_get_buffer(a->block, 0);
}

static int copy_aac(Writer *w, int64_t edge, int final)
{
    Audio *a = &w->audio;
    Decoder *d = &a->source;
    AVPacket *p = d->packet;
    while (!a->done) {
        TRY(checkpoint(w->out));
        if (!p->size) {
            int ret = next_packet(d);
            if (ret < 0) return ret;
            if (!ret) { a->done = 1; break; }
        }
        if (p->pts == AV_NOPTS_VALUE || p->dts == AV_NOPTS_VALUE || p->duration <= 0)
            return AVERROR_INVALIDDATA;
        int64_t pts = av_sat_sub64(p->pts, a->start);
        int64_t end = av_sat_add64(pts, p->duration);
        if (pts >= edge || (!final && end > edge)) break;
        // Keep decoder priming and the partial AAC packet at the cut for MP4 edit lists.
        if (end < -p->duration) { av_packet_unref(p); continue; }
        // A valid sample table does not guarantee decodable AAC. Check the original
        // payload before passing the same compressed bytes to the MP4 muxer.
        TRY(avcodec_send_packet(d->codec, p));
        int ret;
        while ((ret = receive_frame(d)) == 0) TRY(checkpoint(w->out));
        if (ret != AVERROR(EAGAIN)) return ret;
        p->pts = pts;
        p->dts = av_sat_sub64(p->dts, a->start);
        if (pts >= 0) p->duration = FFMIN(p->duration, edge - pts);
        av_packet_rescale_ts(p, d->stream->time_base, a->track->time_base);
        p->stream_index = a->track->index;
        p->pos = -1;
        TRY(av_interleaved_write_frame(w->out, p));
    }
    return 0;
}

// Pull a single converted block. Snap sub-tick timestamp jitter, but preserve real gaps.
static int next_samples(Audio *a)
{
    AVFrame *dst = a->converted;
    AVFrame *target = a->block;
    AVRational clock = {1, target->sample_rate};
    AVRational base = a->source.stream->time_base;
    while (!a->done) {
        int got = next_frame(&a->source);
        if (got < 0) return got;
        if (!got && !swr_is_initialized(a->swr)) break;
        AVFrame *src = got ? a->source.frame : NULL;
        int64_t pts = a->next_pts;
        if (src) {
            if (src->sample_rate <= 0 || src->ch_layout.nb_channels < 1 || src->ch_layout.nb_channels > 8 ||
                (a->encoder && src->ch_layout.nb_channels != target->ch_layout.nb_channels))
                return AVERROR_INPUT_CHANGED;
            if (src->ch_layout.order == AV_CHANNEL_ORDER_UNSPEC)
                av_channel_layout_default(&src->ch_layout, src->ch_layout.nb_channels);
            if (src->best_effort_timestamp != AV_NOPTS_VALUE) {
                int64_t at = av_rescale_q(src->best_effort_timestamp, base, clock);
                int64_t delay = swr_is_initialized(a->swr) ? swr_get_delay(a->swr, clock.den) : 0;
                at = av_sat_sub64(av_sat_sub64(at, a->start), delay);
                int64_t tick = av_rescale_q(1, base, clock);
                if (pts == AV_NOPTS_VALUE || at < av_sat_sub64(pts, tick) || at > av_sat_add64(pts, tick))
                    pts = at;
            }
        }
        if (pts == AV_NOPTS_VALUE) return AVERROR_INVALIDDATA;
        av_frame_unref(dst);
        dst->format = target->format;
        dst->sample_rate = target->sample_rate;
        TRY(av_channel_layout_copy(&dst->ch_layout, &target->ch_layout));
        TRY(swr_convert_frame(a->swr, dst, src));
        dst->pts = pts;
        a->next_pts = av_sat_add64(pts, dst->nb_samples);
        if (dst->nb_samples > 0) return 1;
        if (!got) break;
    }
    a->done = 1;
    return 0;
}

// Fill holes on the source sample clock with silence, not a time-compressed splice.
static int fill_samples(Audio *a, uint8_t **out, int n)
{
    AVFrame *data = a->converted;
    int channels = a->block->ch_layout.nb_channels;
    TRY(av_samples_set_silence(out, 0, n, channels, a->block->format));
    int pos = 0;
    while (pos < n) {
        int64_t now = a->cursor + pos;
        if (a->next_pts <= now) {
            TRY(next_samples(a));
            if (a->done) break;
        } else if (data->pts > now) {
            pos += (int)FFMIN(data->pts - now, n - pos);
        } else {
            int take = (int)FFMIN(a->next_pts - now, n - pos);
            TRY(av_samples_copy(out, data->extended_data, pos,
                                (int)(now - data->pts), take, channels, a->block->format));
            pos += take;
        }
    }
    return pos;
}

int ashen_monitor_open(Audio **handle, const char *path, int64_t num, int64_t den,
                       Cancelled cancel, void *flag)
{
    Audio *a = *handle = av_mallocz(sizeof(*a));
    if (!a) return AVERROR(ENOMEM);
    TRY(open_decoder(&a->source, path, AVMEDIA_TYPE_AUDIO, (AVIOInterruptCB){cancel, flag}));
    TRY(prepare_pcm(a, 48000, num, den));
    a->block->format = AV_SAMPLE_FMT_S16;
    av_channel_layout_default(&a->block->ch_layout, 2);
    return 0;
}

int ashen_monitor_read(Audio *a, int16_t *samples, int frames)
{
    if (a->done) return 0;
    TRY(checkpoint(a->source.in));
    uint8_t *planes[] = {(uint8_t *)samples};
    int written = fill_samples(a, planes, frames);
    if (written > 0) a->cursor += written;
    return written;
}

void ashen_monitor_close(Audio *a)
{
    if (!a) return;
    close_audio(a);
    av_free(a);
}

static int audio_until(Writer *w, int64_t time, int final)
{
    Audio *a = &w->audio;
    if (!a->track) return 0;
    if (!a->encoder)
        return copy_aac(w, av_rescale_q(time, w->video->time_base, a->source.stream->time_base), final);

    AVCodecContext *enc = a->encoder;
    int64_t edge = av_rescale_q(time, w->video->time_base, enc->time_base);
    AVFrame *block = a->block, *data = a->converted;
    while (!a->done && a->cursor < edge) {
        TRY(checkpoint(w->out));
        if (a->cursor == AV_NOPTS_VALUE) {
            TRY(next_samples(a));
            if (a->done) break;
            if (a->next_pts <= 0) continue;
            a->cursor = FFMAX(data->pts, 0);
        }
        if (a->cursor >= edge || (!final && edge - a->cursor < enc->frame_size)) break;
        int n = (int)FFMIN(edge - a->cursor, enc->frame_size);
        TRY(av_frame_make_writable(block));
        int pos = fill_samples(a, block->extended_data, n);
        if (pos < 0) return pos;
        if (pos) {
            block->pts = a->cursor;
            block->nb_samples = pos;
            TRY(encode(w, enc, a->track, block));
            a->cursor += pos;
        }
    }
    return final ? encode(w, enc, a->track, NULL) : 0;
}

int ashen_writer_open(Writer **handle, const char *path, int width, int height, int scale,
                      const char *audio, int64_t start_num, int64_t start_den,
                      Cancelled cancel, void *flag, int nvenc)
{
    Writer *w = *handle = av_mallocz(sizeof(*w));
    if (!w) return AVERROR(ENOMEM);
    TRY(avformat_alloc_output_context2(&w->out, NULL, "mp4", path));
    w->out->interrupt_callback = (AVIOInterruptCB){cancel, flag};
    w->out->avoid_negative_ts = AVFMT_AVOID_NEG_TS_DISABLED;
    // A delayed or short audio stream must not queue ten seconds of high-rate video.
    w->out->max_interleave_delta = AV_TIME_BASE;
    w->nvenc = nvenc;
    const AVCodec *codec = avcodec_find_encoder_by_name(nvenc ? "h264_nvenc" : "libx264");
    if (!codec) return codec_status(w, NULL, AVERROR_ENCODER_NOT_FOUND);
    w->width = width;
    w->height = height;
    w->video = avformat_new_stream(w->out, NULL);
    AVCodecContext *enc = w->encoder = avcodec_alloc_context3(codec);
    w->yuv = av_frame_alloc();
    w->rgb = av_frame_alloc();
    w->compressed = av_packet_alloc();
    w->sws = sws_alloc_context();
    if (!w->video || !enc || !w->yuv || !w->rgb || !w->compressed || !w->sws)
        return AVERROR(ENOMEM);
    enc->width = width + (width & 1);
    enc->height = height + (height & 1);
    enc->pix_fmt = AV_PIX_FMT_YUV420P;
    enc->time_base = (AVRational){1, scale};
    enc->thread_count = 4;
    // Keep decode and presentation order identical on output, including irregular holds.
    enc->max_b_frames = 0;
    enc->flags |= AV_CODEC_FLAG_GLOBAL_HEADER | AV_CODEC_FLAG_FRAME_DURATION;
    if (nvenc) {
        TRY(codec_status(w, enc, av_opt_set(enc->priv_data, "preset", "p4", 0)));
        TRY(codec_status(w, enc, av_opt_set(enc->priv_data, "tune", "hq", 0)));
        TRY(codec_status(w, enc, av_opt_set(enc->priv_data, "rc", "constqp", 0)));
        TRY(codec_status(w, enc, av_opt_set_int(enc->priv_data, "qp", 16, 0)));
        TRY(codec_status(w, enc, av_opt_set_int(enc->priv_data, "rc-lookahead", 0, 0)));
    } else {
        TRY(av_opt_set(enc->priv_data, "crf", "16", 0));
    }
    TRY(codec_status(w, enc, av_opt_set(enc->priv_data, "profile", "high", 0)));
    w->rgb->width = w->yuv->width = enc->width;
    w->rgb->height = w->yuv->height = enc->height;
    w->rgb->format = AV_PIX_FMT_RGB24;
    w->yuv->format = enc->pix_fmt;
    w->sws->threads = width * height >= 1280 * 720 ? 4 : 1;
    TRY(av_frame_get_buffer(w->yuv, 0));

    int64_t movie_scale = scale;
    if (audio) {
        TRY(open_audio(w, audio, start_num, start_den));
        int rate = w->audio.track->codecpar->sample_rate;
        int64_t common = scale / av_gcd(scale, rate) * rate;
        if (common <= 1000000000) movie_scale = common;
    }
    TRY(av_opt_set_int(w->out->priv_data, "movie_timescale", movie_scale, 0));
    TRY(av_opt_set_int(w->out->priv_data, "video_track_timescale", scale, 0));
    TRY(av_opt_set(w->out->priv_data, "movflags", "+faststart", 0));
    return avio_open2(&w->out->pb, path, AVIO_FLAG_WRITE, &w->out->interrupt_callback, NULL);
}

int ashen_writer_frame(Writer *w, const uint8_t *rgb, size_t bytes, int64_t pts, int64_t duration)
{
    w->nvenc_failed = 0;
    TRY(checkpoint(w->out));
    if (!w->frames) {
        AVCodecContext *enc = w->encoder;
        enc->framerate = (AVRational){enc->time_base.den, (int)duration};
        TRY(codec_status(w, enc, avcodec_open2(enc, enc->codec, NULL)));
        TRY(avcodec_parameters_from_context(w->video->codecpar, enc));
        w->video->time_base = enc->time_base;
        TRY(avformat_write_header(w->out, NULL));
    }
    int row = w->width * 3;
    size_t size = (size_t)row * w->height;
    if (bytes < size) return AVERROR(EINVAL);
    TRY(av_frame_make_writable(w->yuv));
    if (w->width == w->rgb->width && w->height == w->rgb->height &&
        bytes >= size + AV_INPUT_BUFFER_PADDING_SIZE && !w->rgb->buf[0]) {
        // Borrow the packed frame only for the synchronous conversion. No data escapes.
        w->rgb->data[0] = (uint8_t *)rgb;
        w->rgb->linesize[0] = row;
        int ret = sws_scale_frame(w->sws, w->yuv, w->rgb);
        w->rgb->data[0] = NULL;
        TRY(ret);
    } else {
        if (!w->rgb->buf[0]) {
            TRY(av_frame_get_buffer(w->rgb, 0));
            memset(w->rgb->data[0], 0, (size_t)w->rgb->linesize[0] * w->rgb->height);
        }
        for (int i = 0; i < w->height; i++)
            memcpy(w->rgb->data[0] + (size_t)i * w->rgb->linesize[0], rgb + (size_t)i * row, row);
        TRY(sws_scale_frame(w->sws, w->yuv, w->rgb));
    }
    w->yuv->pts = pts;
    w->yuv->duration = duration;
    TRY(encode(w, w->encoder, w->video, w->yuv));
    w->frames++;
    return audio_until(w, pts + duration, 0);
}

int ashen_writer_finish(Writer *w, int64_t end)
{
    w->nvenc_failed = 0;
    if (!w->frames) return AVERROR_INVALIDDATA;
    TRY(encode(w, w->encoder, w->video, NULL));
    if (w->packets != w->frames || w->next_pts != end)
        return codec_status(w, w->encoder, AVERROR_INVALIDDATA);
    TRY(audio_until(w, end, 1));
    TRY(checkpoint(w->out));
    TRY(av_write_trailer(w->out));
    return avio_closep(&w->out->pb);
}
