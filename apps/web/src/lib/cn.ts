import { clsx, type ClassValue } from 'clsx';
import { extendTailwindMerge } from 'tailwind-merge';

/**
 * tailwind-merge must know the custom type scale and radii, otherwise it reads `text-h1` as a
 * colour and drops it when merged with `text-ink` (and vice versa).
 */
const twMerge = extendTailwindMerge({
  extend: {
    theme: {
      text: ['display', 'h1', 'h2', 'h3', 'body', 'body-sm', 'caption', 'num-hero', 'num-table'],
      radius: ['xs', 'sm', 'md', 'lg', 'full'],
      shadow: ['overlay'],
    },
  },
});

export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}
