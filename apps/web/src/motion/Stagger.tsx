import type { CSSProperties, ElementType, ReactNode } from 'react';

import { cn } from '../lib/cn';
import { useMotionPrefs } from './prefs';

interface StaggerItemProps {
  /** Position in the list; rows after the 12th arrive together with the 12th. */
  index: number;
  as?: ElementType;
  className?: string;
  style?: CSSProperties;
  children: ReactNode;
}

/**
 * One row of a staggered list. Uses the CSS `animate-rise` keyframes (transform + opacity only);
 * reduced motion zeroes the distance and the delay through the tokens.
 */
export function StaggerItem({
  index,
  as: Tag = 'div',
  className,
  style,
  children,
}: StaggerItemProps) {
  const { staggerDelay } = useMotionPrefs();
  return (
    <Tag
      className={cn('animate-rise', className)}
      style={{ ...style, animationDelay: `${staggerDelay(index)}ms` }}
    >
      {children}
    </Tag>
  );
}
