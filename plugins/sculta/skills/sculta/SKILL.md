---
name: sculta
description: Create and revise parametric 3D models, static game props, product mockups, printable parts and multi-view previews with Sculta. Export GLB, OBJ, STL or STEP. Use a rigging tool for animated or skinned assets.
---
# Sculta

Run [scripts/sculta](scripts/sculta) relative to this skill directory from the asset workspace.
In Fabric the launcher is `~/dev/weft-fabric/plugins/sculta/skills/sculta/scripts/sculta`.
The commands below abbreviate that path to `sculta`. The launcher caches the
[upstream WASM CLI](https://github.com/wrong-nebula/sculta) on first use with npm
and Node 18+. Subsequent runs need only Node and Bash. No project install or MCP server is needed.

## Build a model

Start with the target dimensions, units, pivot, visible distance and part count.
Keep a small editable `.pipe` source alongside the export or in the project's authoring tree.
Sculta uses Z up and metres by default. GLB converts to Y up and metres.
For a grounded prop, put the lowest point at Z = 0.

A two-piece display stand in metres, with its origin at the centre of the footprint:

```text
base = cyl(0.18,0.04,segs=24,z0=0) | mat("oak",color=(0.42,0.23,0.11),roughness=0.7)
post = cyl(0.025,0.32,segs=12,z0=0.04) | mat("brass",color=(0.62,0.4,0.15),metallic=0.8,roughness=0.3)
```

```sh
sculta eval --scene --strict --out stand.glb --render stand.png --view quad stand.pipe
sculta lint stand.pipe
```

- Use `--scene` to include every named part. The default exports only the last modified part.
- Give each part its material factors. Reusing a name alone can yield default gray.
- Use `revolve([(radius,z), ...])` for turned profiles and `pattern_radial` for repeating details.
  Check `sculta spec --topic scene` or `sculta spec --topic curves` for exact syntax.
- For dimensioned parts use explicit units, e.g. `--unit mm` for millimetre inputs.
  Inspect fit and clearances before fabrication. Separate touching parts remain separate solids.

## Verify the delivered file

Inspect the preview, bounding box, part count and lint output. Fix unintended
gaps and intersections in the source. Strict mode checks individual geometry,
so it can still pass with disconnected or overlapping pieces.
Read back the export in the target application when available. For the example,
expect two parts, a 0.36 m total height and the base on the ground.
For games check triangle count and materials at gameplay distance.
Preserve originals when editing imports. A GLB round trip can discard animation,
skin weights, morph targets and texture channels.
