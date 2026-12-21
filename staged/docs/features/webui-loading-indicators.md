# Web UI loading indicators

The web UI uses the shared metaball loader for busy states. Full-view loading uses a 56 px loader, while controls and inline states use a size matched to their layout. Every size shows the morphing goo; all loaders share one WebGL context and copy their frame into their own 2D canvas. The SVG bead ring appears only if WebGL is unavailable or its context is lost. Reduced motion shows one still frame.

The component is `packages/kollabor-webui/frontend/src/components/ui/metaball-loader.tsx`. Busy-state sites use it directly and should not add independent spinning icons.
