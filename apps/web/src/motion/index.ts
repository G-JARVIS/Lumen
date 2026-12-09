/**
 * The motion layer. Components animate only through these exports or the CSS motion utilities
 * (animate-rise, animate-fade-in, animate-draw-in, lift, skeleton); importing `motion` or
 * `@number-flow/react` elsewhere is a lint error.
 */
export { AnimatedMoney, AnimatedNumber } from './AnimatedNumber';
export { ChartReveal } from './ChartReveal';
export { MotionProvider } from './MotionProvider';
export { motionPrefsFor, useMotionPrefs, usePrefersReducedMotion, type MotionPrefs } from './prefs';
export { RouteTransition } from './RouteTransition';
export { StaggerItem } from './Stagger';
export { transitions } from './transitions';
// Re-exported for the few components that need gesture/spring motion (review stack, drawers).
export { AnimatePresence, motion } from 'motion/react';
