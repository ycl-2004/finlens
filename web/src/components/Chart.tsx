import { BarChart, LineChart } from "echarts/charts";
import { DataZoomComponent, GridComponent, LegendComponent, MarkLineComponent, TooltipComponent } from "echarts/components";
import * as echarts from "echarts/core";
import { CanvasRenderer, SVGRenderer } from "echarts/renderers";
import { useEffect, useRef } from "react";

echarts.use([
  LineChart,
  BarChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  DataZoomComponent,
  MarkLineComponent,
  CanvasRenderer,
  SVGRenderer,
]);

export type ChartOption = echarts.EChartsCoreOption;
export type ChartInstance = echarts.ECharts;

type Props = {
  option: ChartOption;
  height: number;
  label: string;
  renderer?: "canvas" | "svg";
  onReady?: (chart: ChartInstance | null) => void;
};

/**
 * Thin tree-shaken ECharts mount with ResizeObserver support.
 * Skips rendering safely in non-layout environments (e.g. jsdom unit tests) where dimensions are zero.
 */
export function Chart({ option, height, label, renderer = "svg", onReady }: Props) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<ChartInstance | null>(null);
  const readyRef = useRef(onReady);
  readyRef.current = onReady;

  useEffect(() => {
    const node = hostRef.current;
    if (!node) return;
    // jsdom lacks real canvas/layout metrics; skip init when running headless unit tests without dimensions
    const hasBox = node.clientWidth > 0 || node.clientHeight > 0;
    if (!hasBox && typeof navigator !== "undefined" && /jsdom/i.test(navigator.userAgent)) {
      return;
    }

    const chart = echarts.init(node, null, { renderer });
    chartRef.current = chart;
    readyRef.current?.(chart);

    let observer: ResizeObserver | undefined;
    if (typeof ResizeObserver !== "undefined") {
      observer = new ResizeObserver(() => chart.resize());
      observer.observe(node);
    }
    const onWindowResize = () => chart.resize();
    window.addEventListener("resize", onWindowResize);

    return () => {
      window.removeEventListener("resize", onWindowResize);
      observer?.disconnect();
      readyRef.current?.(null);
      chart.dispose();
      chartRef.current = null;
    };
  }, [renderer]);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    chart.setOption({ animation: false, ...option }, { notMerge: true });
    chart.resize();
  }, [option, height]);

  return <div ref={hostRef} role="img" aria-label={label} className="w-full" style={{ height }} />;
}
