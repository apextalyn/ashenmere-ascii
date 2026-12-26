# Render fixtures

`synthetic_render_hashes` generates the same 201 × 113 RGB pattern as
`pattern.png`. It checks five cases in `observations.json` against six SHA-256
hashes each. The references use FreeType 2.14.3 and Windows Consolas Regular.
Run the [Rust tests](../../CONTRIBUTING.md) with `--nocapture` to see each match
or the skip message if the system font is missing or differs.

Cell IDs use little-endian 32-bit integers. Masks, colors and active flags use
row-major bytes. Text hashes include spaces and LF line endings. Pixel hashes
cover raw RGB or RGBA bytes. Keep the inputs and expected hashes fixed.

`frame-90.png` is the first frame of `rotated-vfr.mp4` after rotation.
The project files exercise both older settings and exact frame timing.
