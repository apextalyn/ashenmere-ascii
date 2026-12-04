"""Local diagnostic: test hardware encoders, not just encoder names."""
import platform
import av
from ashenmere_ascii.studio_encoding import probe_hardware, software_encoder


def run():
    print(platform.platform(), '\nBundled software encoder:', software_encoder(), flush=True)
    print('PyAV libraries:', av.library_versions, flush=True)
    for w, h in ((576, 576), (1920, 1080)):
        result = probe_hardware(w, h, 30)
        print(f'{w}x{h}:', result or 'No working hardware H.264 encoder found', flush=True)
    try:
        import wgpu
        adapter = wgpu.gpu.request_adapter_sync(power_preference='high-performance')
        print('wgpu adapter:', adapter.info)
        adapter.request_device_sync()
        print('wgpu device: OK (not a renderer benchmark)')
    except ImportError:
        print('wgpu: not installed (optional; not required by Ashenmere ASCII)')
    except Exception as e:
        print('wgpu:', e)


if __name__ == '__main__':
    run()
