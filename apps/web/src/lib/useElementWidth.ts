import { useCallback, useRef, useState } from 'react';

/**
 * Size of an element, tracked with ResizeObserver (charts lay out in pixels). Returns a callback
 * ref; sizes are 0 until the first measurement, so charts render their frame without marks first.
 */
export function useElementSize<T extends HTMLElement>(): [
  (node: T | null) => void,
  { width: number; height: number },
] {
  const [size, setSize] = useState({ width: 0, height: 0 });
  const observer = useRef<ResizeObserver | null>(null);
  const ref = useCallback((node: T | null) => {
    observer.current?.disconnect();
    observer.current = null;
    if (!node) return;
    const update = (w: number, h: number) =>
      setSize((s) =>
        s.width === Math.round(w) && s.height === Math.round(h)
          ? s
          : { width: Math.round(w), height: Math.round(h) },
      );
    const rect = node.getBoundingClientRect();
    update(rect.width, rect.height);
    observer.current = new ResizeObserver(([entry]) =>
      update(entry.contentRect.width, entry.contentRect.height),
    );
    observer.current.observe(node);
  }, []);
  return [ref, size];
}

/** Width only (see useElementSize). */
export function useElementWidth<T extends HTMLElement>(): [(node: T | null) => void, number] {
  const [ref, size] = useElementSize<T>();
  return [ref, size.width];
}
