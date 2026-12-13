import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import type { ComponentProps } from "react";
import { twMerge } from "tailwind-merge";
const styles = cva(
  "inline-flex justify-center items-center gap-2 rounded-full text-sm font-semibold px-4 py-2.5 disabled:opacity-50 transition-colors",
  {
    variants: {
      variant: {
        default: "bg-[#121515] text-white hover:bg-[#383b3b]",
        outline: "bg-white border border-[#dae0dc] hover:bg-[#f5f8f5]",
        accent: "bg-[#cdf56a] text-[#132c23] hover:bg-[#daf899]",
      },
    },
    defaultVariants: { variant: "default" },
  },
);
export function Button({
  variant,
  asChild,
  className,
  ...props
}: ComponentProps<"button"> &
  VariantProps<typeof styles> & { asChild?: boolean }) {
  const Comp = asChild ? Slot : "button";
  return (
    <Comp className={twMerge(styles({ variant }), className)} {...props} />
  );
}
