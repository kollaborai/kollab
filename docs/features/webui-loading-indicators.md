# Web UI loading indicators

The web UI uses the shared metaball loader for busy states. Full-view loading uses a 56 px loader, while controls and inline states use a size matched to their layout. Loaders below 32 px render as SVG and never create a WebGL context. Larger loaders fall back to the SVG bead ring if WebGL is unavailable or its context is lost. Both renderers stop moving when reduced motion is preferred.

The component is `packages/kollabor-webui/frontend/src/components/ui/metaball-loader.tsx`. Busy-state sites use it directly and should not add independent spinning icons.
