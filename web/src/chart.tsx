import { useEffect, useRef } from "react";
import * as echarts from "echarts/core";
import { BarChart, LineChart, ScatterChart } from "echarts/charts";
import { GridComponent, LegendComponent, MarkLineComponent, TooltipComponent } from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import { COLORS } from "./ui";

echarts.use([BarChart, LineChart, ScatterChart, GridComponent, LegendComponent, MarkLineComponent, TooltipComponent, CanvasRenderer]);

const BASE: echarts.EChartsCoreOption = {
  animation: false,
  textStyle: { fontFamily: "Archivo Variable, system-ui, sans-serif", fontSize: 11, color: COLORS.ink2 },
  grid: { left: 44, right: 12, top: 16, bottom: 28, containLabel: false },
  tooltip: {
    trigger: "axis",
    backgroundColor: COLORS.ink,
    borderWidth: 0,
    borderRadius: 0,
    padding: [7, 10],
    extraCssText: "box-shadow:none;",
    textStyle: { color: "#ffffff", fontSize: 11, fontFamily: "Archivo Variable, system-ui, sans-serif" },
    axisPointer: { type: "line", lineStyle: { color: COLORS.ink3, width: 1 }, shadowStyle: { color: "rgba(20,32,28,0.05)" } },
  },
};

export function axis(extra: Record<string, unknown> = {}) {
  return {
    axisLine: { lineStyle: { color: COLORS.lineStrong } },
    axisTick: { show: false },
    splitLine: { lineStyle: { color: "#e8ebe7" } },
    axisLabel: { color: COLORS.ink3, fontSize: 10 },
    nameTextStyle: { color: COLORS.ink3, fontSize: 10 },
    ...extra,
  };
}

export function Chart(props: { option: echarts.EChartsCoreOption; height: number; onClick?: (p: unknown) => void }) {
  const el = useRef<HTMLDivElement>(null);
  const inst = useRef<echarts.ECharts | null>(null);
  const click = useRef(props.onClick);
  click.current = props.onClick;

  useEffect(() => {
    if (!el.current) return;
    const c = echarts.init(el.current, undefined, { renderer: "canvas" });
    inst.current = c;
    c.on("click", (p) => click.current?.(p));
    const ro = new ResizeObserver(() => c.resize());
    ro.observe(el.current);
    return () => {
      ro.disconnect();
      c.dispose();
    };
  }, []);

  useEffect(() => {
    inst.current?.setOption({ ...BASE, ...props.option }, true);
  }, [props.option]);

  return <div ref={el} style={{ height: props.height, width: "100%" }} />;
}
