import * as echarts from "echarts";
import { useEffect, useRef, useState } from "react";
import type { ChartKind, ChartSpec, ChatMessage } from "../types/agent";
import { ResultTable } from "./ResultTable";

type View = "table" | ChartKind;

function viewStorageKey(turnId: string) {
    return `shopkeeper-result-view:${turnId}`;
}

function restoreView(turnId: string | undefined): View {
    if (turnId) {
        try {
            const saved = sessionStorage.getItem(viewStorageKey(turnId));
            if (saved === "line" || saved === "bar") return saved;
        } catch { /* 禁用存储时，使用默认视图。 */ }
    }
    return "table";
}

function ResultChart({ chart, kind }: { chart: ChartSpec; kind: ChartKind }) {
    const container = useRef<HTMLDivElement>(null);

    useEffect(() => {
        if (!container.current) return;

        const instance = echarts.init(container.current);
        instance.setOption({
            tooltip: { trigger: "axis", renderMode: "richText" },
            xAxis: { type: "category", name: chart.x_axis, data: chart.labels },
            yAxis: { type: "value", name: chart.y_axis },
            series: [{ type: kind, name: chart.y_axis, data: chart.values }],
        });

        const observer = new ResizeObserver(() => instance.resize());
        observer.observe(container.current);

        return () => {
            observer.disconnect();
            instance.dispose();
        };
    }, [chart, kind]);

    return <div ref={container} className="mt-4 h-72 w-full" />;
}

export function ResultView({ message }: { message: ChatMessage }) {
    const { chart, explanation, executedSql, turnId } = message;
    const [view, setView] = useState<View>(() => restoreView(turnId));
    const hasTable = message.result !== undefined;
    const selected = view !== "table" && chart?.kinds.includes(view)
        ? view
        : hasTable ? "table" : chart?.kinds[0];

    function selectView(next: View) {
        setView(next);
        if (turnId) {
            try {
                if (next === "table") sessionStorage.removeItem(viewStorageKey(turnId));
                else sessionStorage.setItem(viewStorageKey(turnId), next);
            } catch { /* 选择仍会在当前页面生效。 */ }
        }
    }

    return (
        <div className="mt-4 space-y-3">
            {explanation && (
                <div className="space-y-2 text-sm">
                    <p className="whitespace-pre-wrap">{explanation.summary}</p>
                    {explanation.metrics.length > 0 && (
                        <details>
                            <summary className="cursor-pointer">参考指标口径</summary>
                            <ul>
                                {explanation.metrics.map((metric) => (
                                    <li key={metric.name}>{metric.name}：{metric.description}</li>
                                ))}
                            </ul>
                        </details>
                    )}
                </div>
            )}

            {executedSql && (
                <details>
                    <summary className="cursor-pointer">查看实际 SQL</summary>
                    <pre className="overflow-x-auto whitespace-pre-wrap text-sm">{executedSql}</pre>
                </details>
            )}

            {chart && selected && (
                <label className="text-sm">
                    结果视图{" "}
                    <select value={selected} onChange={(event) => selectView(event.target.value as View)}>
                        {hasTable && <option value="table">表格</option>}
                        {chart.kinds.map((kind) => (
                            <option key={kind} value={kind}>{kind === "line" ? "折线图" : "柱状图"}</option>
                        ))}
                    </select>
                </label>
            )}

            {chart && selected && selected !== "table"
                ? <ResultChart chart={chart} kind={selected} />
                : hasTable && <ResultTable data={message.result} />}
        </div>
    );
}
