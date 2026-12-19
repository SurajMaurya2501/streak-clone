"use client";

import { useEffect, useRef } from "react";
import type { Candle, Marker, OverlayPoint } from "@/lib/types";

type Overlay = { name: string; color: string; data: OverlayPoint[] };

export function CandleChart({
  candles,
  markers = [],
  overlays = [],
  height = 420,
}: {
  candles: Candle[];
  markers?: Marker[];
  overlays?: Overlay[];
  height?: number;
}) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const node = ref.current;
    if (!node || candles.length === 0) return;

    let disposed = false;
    let chart: { remove: () => void; applyOptions: (opts: object) => void; timeScale: () => { fitContent: () => void } } | null =
      null;
    let observer: ResizeObserver | null = null;

    void import("lightweight-charts").then((mod) => {
      if (disposed || !ref.current) return;
      const instance = mod.createChart(ref.current, {
        height,
        layout: {
          background: { type: mod.ColorType.Solid, color: "#101826" },
          textColor: "#93a0bb",
        },
        grid: {
          vertLines: { color: "#1c2940" },
          horzLines: { color: "#1c2940" },
        },
        rightPriceScale: { borderColor: "#243049" },
        timeScale: { borderColor: "#243049", timeVisible: true, secondsVisible: false },
      });
      chart = instance;

      const series = instance.addSeries(mod.CandlestickSeries, {
        upColor: "#22c55e",
        downColor: "#f43f5e",
        borderVisible: false,
        wickUpColor: "#22c55e",
        wickDownColor: "#f43f5e",
      });
      series.setData(
        candles.map((bar) => ({
          time: bar.time as never,
          open: bar.open,
          high: bar.high,
          low: bar.low,
          close: bar.close,
        })),
      );

      for (const overlay of overlays) {
        if (!overlay.data.length) continue;
        const line = instance.addSeries(mod.LineSeries, {
          color: overlay.color,
          lineWidth: 2,
          priceLineVisible: false,
          lastValueVisible: false,
        });
        line.setData(overlay.data.map((point) => ({ time: point.time as never, value: point.value })));
      }

      if (markers.length) {
        mod.createSeriesMarkers(
          series,
          markers.map((marker) => ({
            time: marker.time as never,
            position: marker.position,
            color: marker.color,
            shape: marker.shape,
            text: marker.text,
          })),
        );
      }

      instance.timeScale().fitContent();
      observer = new ResizeObserver(() => {
        instance.applyOptions({ width: ref.current?.clientWidth ?? 0 });
      });
      observer.observe(ref.current);
    });

    return () => {
      disposed = true;
      observer?.disconnect();
      chart?.remove();
    };
  }, [candles, markers, overlays, height]);

  if (!candles.length) {
    return <p className="text-sm text-muted">No candles to plot yet.</p>;
  }

  return <div ref={ref} className="w-full overflow-hidden rounded-xl" style={{ height }} />;
}
