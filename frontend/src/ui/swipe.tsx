import type { LucideIcon } from "lucide-react";
import { type ReactNode, useEffect, useRef, useSyncExternalStore } from "react";
import { cx } from "@/lib/cx";

export interface SwipeAction {
  icon: LucideIcon;
  /** Relleno que asoma por detrás, y su tinta. */
  fill: string;
  ink: string;
  run: () => void;
}

const coarse = matchMedia("(pointer: coarse)");
const onChange = (notify: () => void) => {
  coarse.addEventListener("change", notify);
  return () => coarse.removeEventListener("change", notify);
};
const useIsTouch = () => useSyncExternalStore(onChange, () => coarse.matches);

const SHOWN = 0.8;
const DONE = 0.2;

/**
 * Una fila que, con el dedo, se aparta deslizándola: hacia la derecha hace `start` y hacia la
 * izquierda `end`. Es un atajo: las dos cosas tienen también su botón.
 *
 * El deslizamiento es el del navegador, con sus puntos de parada. Tres columnas del ancho de
 * la fila: la acción, el contenido y la otra acción.
 */
export function SwipeRow({
  start,
  end,
  className,
  children,
}: {
  start: SwipeAction;
  end: SwipeAction;
  className?: string;
  children: ReactNode;
}) {
  const isTouch = useIsTouch();
  if (!isTouch) return <li className={className}>{children}</li>;
  return (
    <Swiped start={start} end={end} className={className}>
      {children}
    </Swiped>
  );
}

function Swiped({
  start,
  end,
  className,
  children,
}: {
  start: SwipeAction;
  end: SwipeAction;
  className: string | undefined;
  children: ReactNode;
}) {
  const row = useRef<HTMLLIElement>(null);
  const track = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const run = useRef({ start: start.run, end: end.run });
  useEffect(() => {
    run.current = { start: start.run, end: end.run };
  });

  useEffect(() => {
    const [item, box, inner] = [row.current, track.current, content.current];
    if (!item || !box || !inner) return;
    let isTouched = false;
    let isLeaving = false;
    // Hay que colocarla en el centro antes de vigilarla: ese primer salto no es un gesto.
    const center = () => {
      box.scrollLeft = box.clientWidth;
    };
    const onTouch = () => {
      isTouched = true;
    };
    async function leave(side: "start" | "end") {
      if (isLeaving || !item) return;
      isLeaving = true;
      sizes.disconnect();
      const isStill = matchMedia("(prefers-reduced-motion: reduce)").matches;
      await item
        .animate([{ height: `${item.offsetHeight}px` }, { height: "0px" }], {
          duration: isStill ? 120 : 240,
          easing: "ease",
          fill: "forwards",
        })
        .finished.catch(() => undefined);
      run.current[side]();
    }
    const watch = new IntersectionObserver(
      (entries) => {
        const entry = entries.at(-1);
        if (!entry?.rootBounds) return;
        // Al irse una fila, la siguiente puede heredar el impulso del dedo: si nadie la ha
        // tocado, vuelve a su sitio.
        if (!isTouched) {
          if (entry.intersectionRatio < SHOWN) center();
          return;
        }
        const side = entry.boundingClientRect.x > entry.rootBounds.x ? "start" : "end";
        item.toggleAttribute("data-near", entry.intersectionRatio < SHOWN);
        if (entry.intersectionRatio < DONE) void leave(side);
      },
      { root: box, threshold: [DONE, SHOWN] },
    );
    const sizes = new ResizeObserver(center);
    center();
    sizes.observe(box);
    watch.observe(inner);
    box.addEventListener("touchstart", onTouch, { passive: true });
    return () => {
      watch.disconnect();
      sizes.disconnect();
      box.removeEventListener("touchstart", onTouch);
    };
  }, []);

  return (
    <li ref={row} className={cx("group/swipe relative overflow-clip", className)}>
      <div
        ref={track}
        className="grid snap-x snap-mandatory grid-cols-[100%_100%_100%] overflow-x-scroll overflow-y-clip overscroll-x-none [scrollbar-width:none]"
      >
        <Behind action={start} />
        <div ref={content} className="relative snap-start bg-surface">
          {children}
        </div>
        <Behind action={end} isEnd />
      </div>
    </li>
  );
}

function Behind({ action, isEnd }: { action: SwipeAction; isEnd?: boolean }) {
  const { icon: Icon, fill, ink } = action;
  return (
    <span
      aria-hidden="true"
      className={cx("flex snap-start items-center px-6", !isEnd && "justify-end")}
      style={{ background: fill, color: ink }}
    >
      <Icon
        size={22}
        className="transition-transform duration-150 group-data-near/swipe:scale-125 motion-reduce:transition-none"
      />
    </span>
  );
}
