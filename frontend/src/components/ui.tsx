"use client";

import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes } from "react";

export function Card({
  title,
  action,
  children,
  className = "",
}: {
  title?: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`rounded-2xl border border-line bg-panel/90 shadow-[0_12px_40px_rgba(0,0,0,0.25)] ${className}`}>
      {(title || action) && (
        <header className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
          {title ? <h2 className="text-sm font-semibold tracking-wide">{title}</h2> : <span />}
          {action}
        </header>
      )}
      <div className="p-4">{children}</div>
    </section>
  );
}

export function Button({
  variant = "primary",
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "ghost" | "danger" | "success";
}) {
  const styles = {
    primary: "bg-accent text-white hover:bg-[#3d7aef]",
    ghost: "border border-line bg-panel-2 text-foreground hover:border-accent/50",
    danger: "bg-down text-white hover:bg-[#e11d48]",
    success: "bg-up text-black hover:bg-[#16a34a]",
  }[variant];
  return (
    <button
      type={props.type ?? "button"}
      className={`inline-flex items-center justify-center gap-2 rounded-xl px-3.5 py-2 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-50 ${styles} ${className}`}
      {...props}
    />
  );
}

export function Input(props: InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      {...props}
      className={`w-full rounded-xl border border-line bg-panel-2 px-3 py-2 text-sm outline-none ring-accent/40 focus:ring-2 ${props.className ?? ""}`}
    />
  );
}

export function Select(props: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select
      {...props}
      className={`w-full rounded-xl border border-line bg-panel-2 px-3 py-2 text-sm outline-none ring-accent/40 focus:ring-2 ${props.className ?? ""}`}
    />
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="grid gap-1.5 text-xs text-muted">
      <span>{label}</span>
      {children}
    </label>
  );
}

export function Badge({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: "neutral" | "up" | "down" | "accent";
}) {
  const styles = {
    neutral: "bg-panel-2 text-muted",
    up: "bg-up/15 text-up",
    down: "bg-down/15 text-down",
    accent: "bg-accent/15 text-accent",
  }[tone];
  return <span className={`inline-flex rounded-full px-2 py-0.5 text-[11px] font-medium ${styles}`}>{children}</span>;
}

export function ErrorBanner({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <div className="rounded-xl border border-down/40 bg-down/10 px-3 py-2 text-sm text-down">{message}</div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="text-sm text-muted">{children}</p>;
}
