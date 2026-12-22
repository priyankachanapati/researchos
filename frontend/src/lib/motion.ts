import type { Variants } from "motion/react";

/** Shared easing: a soft "expo-out" used for all entrance motion. */
export const EASE_OUT: [number, number, number, number] = [0.22, 1, 0.36, 1];

export const fadeUp: Variants = {
  hidden: { opacity: 0, y: 8 },
  show: (i: number) => ({ opacity: 1, y: 0, transition: { delay: i * 0.05, duration: 0.35, ease: EASE_OUT } }),
};
