# Rebuilding the motion assets

The production WebPs are already included. This directory is optional. The custom CPU renderer constructs the body, leaf cluster, facial features, limbs, gloves, sneakers, shadows and props in 3D. It writes straight RGBA frames. There are no textures or model files to download.

Use Linux or WSL with Bash 5, GNU C++17 with OpenMP and FFmpeg with both libwebp_anim and libwebp. Run from the extracted kit directory. Allow about 1.5 GiB for raw frames if rebuilding everything. Rebuilding replaces the matching WebPs in the extracted kit.

```bash
cd renderer
bash cc
bash bake.sh gateway login
# Or rebuild all 17
bash bake.sh
```

The temporary frames are written to `../render/`. The app does not use the raw files. See `animate.cpp` for action choreography, `mascot.hpp` for geometry, `props.hpp` for props and `stage.hpp` for lighting and rasterization. The 3D body and limbs use independent transforms. The exported playback rate ranges from 20 to 30 frames per second.

To inspect a rebuild with Linux libwebpdemux.so.2 installed, run the following from this directory.

```bash
g++ -std=c++17 -O3 check.cpp -o check -l:libwebpdemux.so.2
./check ../apps/admin/public/tomato-motion/*.webp > ../checks/animation-audit.csv
```

The audit decodes every animated file and compares a sample of pixels in each frame, checks the four corner pixels for alpha zero and finds the nearest edge of any pixel with alpha above 160. Review warnings and watch each loop after major geometry or timing changes. The gallery uses files directly from the public folder.
