import { lazy, Suspense } from "react";
import type { GemAvatarProps } from "./GemAvatar";
import { cn } from "@/lib/utils";

const GemAvatarView = lazy(() =>
  import("./GemAvatar")
    .then((module) => ({ default: module.GemAvatar }))
    .catch(() => ({ default: GemAvatarPlaceholder })),
);

function GemAvatarPlaceholder({ size = 32, className, label, live }: GemAvatarProps) {
  return (
    <span
      role={label ? "img" : undefined}
      aria-label={label ?? undefined}
      aria-hidden={!label}
      className={cn("inline-flex shrink-0 items-center justify-center", live === false && "opacity-50 grayscale", className)}
      style={{ width: size, height: size, fontSize: size * 0.56 }}
    >
      💎
    </span>
  );
}

export function LazyGemAvatar(props: GemAvatarProps) {
  return (
    <Suspense fallback={<GemAvatarPlaceholder {...props} />}>
      <GemAvatarView {...props} />
    </Suspense>
  );
}

export { LazyGemAvatar as GemAvatar };
