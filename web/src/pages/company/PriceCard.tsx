import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { components } from "../../api/schema";
import { Chart, type ChartInstance, type ChartOption } from "../../components/Chart";
import { Notice } from "../../components/Notice";
import { calendarDayGap, DASH, figure, num, pct, pp, weekdayDate } from "../../format";
import { Term } from "../../glossary/Term";
import { AXIS, BORDER, DataTable, FONT, HAIRLINE, INK, MUTED, SERIES } from "./chartOptions";

export type PricePoint = components["schemas"]["PricePoint"];
export type PricePeriod = components["schemas"]["PriceHistory"]["period"];

const PERIODS: readonly { value: PricePeriod; label: string }[] = [
  { value: "1mo", label: "1M" },
  { value: "3mo", label: "3M" },
  { value: "6mo", label: "6M" },
  { value: "ytd", label: "YTD" },
  { value: "1y", label: "1Y" },
  { value: "2y", label: "2Y" },
  { value: "5y", label: "5Y" },
  { value: "10y", label: "10Y" },
  { value: "max", label: "Max" },
];

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function esc(value: string): string {
  return value.replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[ch] ?? ch);
}

type Props = {
  ticker: string;
  period: PricePeriod;
  onPeriodChange: (period: PricePeriod) => void;
  points: readonly PricePoint[];
  loading: boolean;
  error: string | null;
  warnings: readonly string[];
  onRetry: () => void;
  expanded: boolean;
  onToggleExpand: () => void;
};

/**
 * Dual-grid synchronized Price vs SPY + Drawdown chart with ECharts dataZoom,
 * expand toggle, keyboard day-by-day stepping, and explicit weekend/holiday trading-day gap clarity.
 */
export function PriceCard({
  ticker,
  period,
  onPeriodChange,
  points,
  loading,
  error,
  warnings,
  onRetry,
  expanded,
  onToggleExpand,
}: Props) {
  const chartRef = useRef<ChartInstance | null>(null);
  const [zoom, setZoom] = useState<[number, number]>([0, 100]);
  const [activeIdx, setActiveIdx] = useState<number | null>(null);

  // Reset zoom and selection whenever the period or ticker series changes
  useEffect(() => {
    setZoom([0, 100]);
    setActiveIdx(null);
  }, [ticker, period, points.length]);

  const zoomed = zoom[0] > 0.2 || zoom[1] < 99.8;
  const visibleCount = useMemo(() => {
    if (!points.length) return 0;
    return Math.max(1, Math.round(((zoom[1] - zoom[0]) / 100) * points.length));
  }, [points.length, zoom]);

  const handleReady = useCallback((chart: ChartInstance | null) => {
    chartRef.current = chart;
    if (!chart) return;
    chart.on("datazoom", () => {
      const opt = chart.getOption() as { dataZoom?: { start?: number; end?: number }[] };
      const dz = opt.dataZoom?.[0];
      if (dz && typeof dz.start === "number" && typeof dz.end === "number") {
        setZoom([dz.start, dz.end]);
      }
    });
    chart.on("updateAxisPointer", (event: unknown) => {
      const axes = (event as { axesInfo?: { value?: number }[] })?.axesInfo;
      const idx = axes?.[0]?.value;
      if (typeof idx === "number" && Number.isInteger(idx)) {
        setActiveIdx(idx);
      }
    });
  }, []);

  const resetZoom = useCallback(() => {
    setZoom([0, 100]);
    chartRef.current?.dispatchAction({ type: "dataZoom", start: 0, end: 100 });
  }, []);

  const stepDay = useCallback(
    (delta: number, edge?: "start" | "end") => {
      if (!points.length) return;
      const startIdx = Math.floor((zoom[0] / 100) * (points.length - 1));
      const endIdx = Math.ceil((zoom[1] / 100) * (points.length - 1));
      let next: number;
      if (edge === "start") next = startIdx;
      else if (edge === "end") next = endIdx;
      else {
        const base = activeIdx ?? endIdx;
        next = Math.min(points.length - 1, Math.max(0, base + delta));
      }
      setActiveIdx(next);

      const chart = chartRef.current;
      if (!chart) return;
      // Pan the dataZoom window cleanly if keyboard stepping exits the visible slice
      if (next < startIdx || next > endIdx) {
        const span = Math.max(1, endIdx - startIdx);
        const newStart = next < startIdx ? next : Math.max(0, next - span);
        const newEnd = Math.min(points.length - 1, newStart + span);
        const startPct = (newStart / Math.max(1, points.length - 1)) * 100;
        const endPct = (newEnd / Math.max(1, points.length - 1)) * 100;
        setZoom([startPct, endPct]);
        chart.dispatchAction({ type: "dataZoom", start: startPct, end: endPct });
      }
      chart.dispatchAction({ type: "showTip", seriesIndex: 0, dataIndex: next });
    },
    [activeIdx, points.length, zoom],
  );

  const onChartKeyDown = useCallback(
    (event: React.KeyboardEvent<HTMLDivElement>) => {
      if (!points.length) return;
      const step = event.shiftKey ? 5 : 1;
      if (event.key === "ArrowLeft") {
        event.preventDefault();
        stepDay(-step);
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        stepDay(step);
      } else if (event.key === "Home") {
        event.preventDefault();
        stepDay(0, "start");
      } else if (event.key === "End") {
        event.preventDefault();
        stepDay(0, "end");
      } else if (event.key === "Escape") {
        setActiveIdx(null);
        chartRef.current?.dispatchAction({ type: "hideTip" });
      }
    },
    [points.length, stepDay],
  );

  const logScale = period === "max";
  const option = useMemo<ChartOption>(() => {
    const dates = points.map((p) => p.date);
    const labelFormatter = (d: string) => {
      const m = Number(d.slice(5, 7)) - 1;
      const day = Number(d.slice(8, 10));
      if (visibleCount <= 65) return `${MONTHS[m]} ${day}`;
      if (visibleCount <= 360) return d.slice(5, 7) === "01" ? `${MONTHS[0]} ${d.slice(0, 4)}` : (MONTHS[m] ?? "");
      return d.slice(0, 4);
    };
    // A month or a year is named once, on its first trading day; the first label may be cut short, so it waits
    const labelled = (index: number) =>
      index > 0 && labelFormatter(dates[index] ?? "") !== labelFormatter(dates[index - 1] ?? "");

    const tooltipFormatter = (params: unknown) => {
      const list = Array.isArray(params) ? params : [];
      const idx = (list[0] as { dataIndex?: number } | undefined)?.dataIndex;
      if (idx == null || !points[idx]) return "";
      const p = points[idx];
      const prev = idx > 0 ? points[idx - 1] : undefined;
      const gap = calendarDayGap(prev?.date, p.date);
      const closedDays = gap - 1;
      const gapLine =
        prev && closedDays > 0
          ? `<div style="color:${MUTED};font-size:11px;margin-bottom:4px">Prev trading day: ${esc(weekdayDate(prev.date))} (market closed ${closedDays}d)</div>`
          : "";
      return [
        `<div style="font-weight:600;margin-bottom:2px">${esc(weekdayDate(p.date))}</div>`,
        gapLine,
        `<div style="display:flex;justify-content:space-between;gap:14px"><span style="color:${MUTED}">Adj. close</span><b>${esc(figure(p.close, "USD"))}</b></div>`,
        `<div style="display:flex;justify-content:space-between;gap:14px"><span style="color:${SERIES[0]}">${esc(ticker)} index</span><b>${esc(num(p.stock_index, 1))}</b></div>`,
        `<div style="display:flex;justify-content:space-between;gap:14px"><span style="color:${SERIES[1]}">SPY index</span><b>${esc(num(p.spy_index, 1))}</b></div>`,
        `<div style="display:flex;justify-content:space-between;gap:14px"><span style="color:${MUTED}">Excess vs SPY</span><b>${esc(pp(p.excess_return_pp, true))}</b></div>`,
        `<div style="display:flex;justify-content:space-between;gap:14px"><span style="color:${MUTED}">Drawdown</span><b>${esc(pct(p.drawdown_pct))}</b></div>`,
      ].join("");
    };

    // The same for both charts, or their days do not line up; an index of six digits needs more room
    const left = logScale ? 68 : 48;
    return {
      textStyle: { fontFamily: FONT },
      axisPointer: { link: [{ xAxisIndex: "all" }] },
      tooltip: {
        trigger: "axis",
        axisPointer: { type: "line", lineStyle: { color: AXIS } },
        backgroundColor: "#ffffff",
        borderColor: BORDER,
        borderWidth: 1,
        padding: [8, 10],
        textStyle: { color: INK, fontSize: 12, fontFamily: FONT },
        extraCssText: "box-shadow:0 4px 12px rgba(26,31,54,.08);border-radius:6px;",
        formatter: tooltipFormatter,
      },
      grid: [
        { left, right: 92, top: 14, height: "53%" },
        { left, right: 92, top: "71%", height: "16%" },
      ],
      xAxis: [
        {
          type: "category",
          gridIndex: 0,
          data: dates,
          boundaryGap: false,
          axisLine: { lineStyle: { color: AXIS } },
          axisTick: { show: false },
          axisLabel: { show: false },
          splitLine: { show: false },
        },
        {
          type: "category",
          gridIndex: 1,
          data: dates,
          boundaryGap: false,
          axisLine: { lineStyle: { color: AXIS } },
          axisTick: { show: false },
          axisLabel: {
            color: MUTED,
            fontSize: 11,
            hideOverlap: true,
            formatter: labelFormatter,
            ...(visibleCount > 65 ? { interval: labelled } : {}),
          },
          splitLine: { show: false },
        },
      ],
      yAxis: [
        {
          // Over decades a linear axis flattens everything before the last few years
          type: logScale ? "log" : "value",
          gridIndex: 0,
          scale: true,
          axisLine: { show: false },
          axisTick: { show: false },
          axisLabel: { color: MUTED, fontSize: 11 },
          splitLine: { lineStyle: { color: HAIRLINE } },
        },
        {
          type: "value",
          gridIndex: 1,
          max: 0,
          splitNumber: 2,
          axisLine: { show: false },
          axisTick: { show: false },
          axisLabel: { color: MUTED, fontSize: 11, formatter: "{value}%" },
          splitLine: { lineStyle: { color: HAIRLINE } },
        },
      ],
      dataZoom: [
        {
          type: "slider",
          xAxisIndex: [0, 1],
          height: 20,
          bottom: 4,
          brushSelect: false,
          borderColor: BORDER,
          fillerColor: "rgba(37,125,224,0.12)",
          handleStyle: { color: SERIES[0], borderColor: SERIES[0] },
          textStyle: { color: MUTED, fontSize: 10 },
          start: zoom[0],
          end: zoom[1],
        },
        {
          type: "inside",
          xAxisIndex: [0, 1],
          zoomOnMouseWheel: "shift",
          moveOnMouseMove: true,
          moveOnMouseWheel: false,
        },
      ],
      series: [
        {
          name: ticker,
          type: "line",
          xAxisIndex: 0,
          yAxisIndex: 0,
          data: points.map((p) => p.stock_index ?? null),
          showSymbol: false,
          lineStyle: { width: 2, color: SERIES[0] },
          itemStyle: { color: SERIES[0] },
          endLabel: {
            show: true,
            color: INK,
            fontSize: 11,
            formatter: (p: { value: unknown }) => (typeof p.value === "number" ? `${ticker} ${num(p.value, 1)}` : ""),
          },
          labelLayout: { moveOverlap: "shiftY" },
          markLine: {
            silent: true,
            symbol: "none",
            label: { show: false },
            lineStyle: { color: AXIS, type: "solid", width: 1 },
            data: [{ yAxis: 100 }],
          },
        },
        {
          name: "SPY",
          type: "line",
          xAxisIndex: 0,
          yAxisIndex: 0,
          data: points.map((p) => p.spy_index ?? null),
          showSymbol: false,
          lineStyle: { width: 2, color: SERIES[1] },
          itemStyle: { color: SERIES[1] },
          endLabel: {
            show: true,
            color: INK,
            fontSize: 11,
            formatter: (p: { value: unknown }) => (typeof p.value === "number" ? `SPY ${num(p.value, 1)}` : ""),
          },
          labelLayout: { moveOverlap: "shiftY" },
        },
        {
          name: "Drawdown",
          type: "line",
          xAxisIndex: 1,
          yAxisIndex: 1,
          data: points.map((p) => p.drawdown_pct ?? null),
          showSymbol: false,
          lineStyle: { width: 1.5, color: SERIES[0] },
          itemStyle: { color: SERIES[0] },
          areaStyle: { color: SERIES[0], opacity: 0.12 },
          endLabel: {
            show: true,
            color: INK,
            fontSize: 11,
            formatter: (p: { value: unknown }) => (typeof p.value === "number" ? pct(p.value) : ""),
          },
        },
      ],
    };
  }, [points, ticker, visibleCount, zoom, logScale]);

  const first = points[0];
  const last = points[points.length - 1];
  const active = activeIdx != null ? points[activeIdx] : undefined;
  const activePrev = activeIdx != null && activeIdx > 0 ? points[activeIdx - 1] : undefined;
  const activeClosed = active && activePrev ? calendarDayGap(activePrev.date, active.date) - 1 : 0;

  const tableRows = useMemo(
    () =>
      points
        .slice()
        .reverse()
        .map((p) => [
          p.date,
          figure(p.close, "USD"),
          num(p.stock_index, 1),
          num(p.spy_index, 1),
          num(p.excess_return_pp),
          pct(p.drawdown_pct),
        ]),
    [points],
  );

  return (
    <article
      className={`min-w-0 rounded-lg border border-line bg-surface px-4 pt-3.5 pb-2.5 ${
        expanded ? "lg:col-span-12" : "lg:col-span-8"
      }`}
    >
      <header className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
        <div className="flex flex-wrap items-baseline gap-2.5">
          <h2 className="text-[13.5px] font-semibold">
            <Term k="card_vs_spy" titleOverride={`${ticker} against SPY`} side="top">
              {ticker} against SPY
            </Term>
          </h2>
          {first && last ? (
            <span className="text-[12px] text-muted">
              {first.date} to {last.date} ·{" "}
              <Term k="excess_return" side="top">
                excess return {pp(last.excess_return_pp, true)}
              </Term>
            </span>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <div role="group" aria-label="Price window" className="flex flex-wrap items-center gap-0.5">
            {PERIODS.map((p) => {
              const on = period === p.value;
              return (
                <button
                  key={p.value}
                  type="button"
                  aria-pressed={on}
                  onClick={() => onPeriodChange(p.value)}
                  className={`h-6 rounded px-1.5 text-[11.5px] font-medium outline-none focus-visible:outline-2 focus-visible:outline-accent ${
                    on ? "bg-accent/12 text-accent" : "text-muted hover:text-ink"
                  }`}
                >
                  {p.label}
                </button>
              );
            })}
          </div>
          {zoomed ? (
            <button
              type="button"
              onClick={resetZoom}
              className="h-6 rounded border border-line px-2 text-[11.5px] text-muted outline-none hover:text-ink focus-visible:border-accent"
            >
              Reset zoom
            </button>
          ) : null}
          <button
            type="button"
            aria-pressed={expanded}
            onClick={onToggleExpand}
            className="h-6 rounded border border-line px-2 text-[11.5px] text-muted outline-none hover:text-ink focus-visible:border-accent"
          >
            {expanded ? "Compact" : "Expand"}
          </button>
        </div>
      </header>

      {error ? (
        <div className="mb-2">
          <Notice>
            <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
              <span>{error}</span>
              <button type="button" onClick={onRetry} className="font-medium underline">
                Retry
              </button>
            </div>
          </Notice>
        </div>
      ) : null}

      {points.length > 0 ? (
        <>
          <div className="mb-1 flex flex-wrap items-center justify-between gap-2 text-[11.5px] text-muted">
            <span>
              <Term k="indexed">Indexed to 100</Term> &amp; <Term k="drawdown">drawdown</Term>
              {logScale ? " · log scale: equal heights are equal percentages" : ""}
              {loading ? " · Updating window…" : ""}
            </span>
            <span aria-live="polite" className="tabular-nums text-ink">
              {active && activeIdx != null ? (
                <>
                  <b>{weekdayDate(active.date)}</b> ({activeIdx + 1}/{points.length}
                  {activeClosed > 0 && activePrev ? ` · closed ${activeClosed}d after ${weekdayDate(activePrev.date)}` : ""})
                  {" · "}Close {figure(active.close, "USD")} · {ticker} {num(active.stock_index, 1)} · SPY{" "}
                  {num(active.spy_index, 1)} · DD {pct(active.drawdown_pct)}
                </>
              ) : (
                <span className="text-faint">Focus chart &amp; press ← / → to inspect day by day</span>
              )}
            </span>
          </div>

          <div
            tabIndex={0}
            aria-label={`${ticker} against SPY daily chart. Press Left or Right arrow to step trading days.`}
            onKeyDown={onChartKeyDown}
            className="rounded-md outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          >
            <Chart
              option={option}
              height={expanded ? 520 : 370}
              label={`${ticker} against SPY and drawdown`}
              renderer="canvas"
              onReady={handleReady}
            />
          </div>

          <p className="mt-1.5 text-[11.5px] text-muted">
            Trading days only (weekends and market holidays omitted). Drag the range bar below or Shift+scroll to zoom.
            {warnings.length ? ` ${warnings.join(" ")}` : ""}
          </p>

          <DataTable
            columns={[
              { label: "Date" },
              { label: "Close" },
              { label: `${ticker} index`, term: "indexed" },
              { label: "SPY index", term: "spy" },
              { label: "Excess pp", term: "excess_return" },
              { label: "Drawdown", term: "drawdown" },
            ]}
            rows={tableRows}
          />
        </>
      ) : (
        <p className="py-12 text-center text-[12.5px] text-muted">
          {loading ? "Loading price history…" : "Price history is unavailable for this company right now."}
        </p>
      )}
    </article>
  );
}
