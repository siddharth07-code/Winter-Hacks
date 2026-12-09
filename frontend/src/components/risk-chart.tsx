"use client";

import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, XAxis, YAxis } from "recharts";

const color: Record<string, string> = {
  immediate: "#ff9290", high: "#f4bf79", planned: "#81b6a9", monitor: "#647c76",
};

export function RiskChart({ counts }: { counts: { label: string; count: number }[] }) {
  return (
    <ResponsiveContainer width="100%" height={145} minWidth={0}>
      <BarChart data={counts} accessibilityLayer={false} margin={{ top: 6, right: 10, bottom: 5, left: 0 }}>
        <CartesianGrid vertical={false} stroke="#273531" />
        <XAxis dataKey="label" axisLine={false} tickLine={false} tick={{ fill: "#adbbb6", fontSize: 11 }} />
        <YAxis allowDecimals={false} width={32} axisLine={false} tickLine={false} tick={{ fill: "#adbbb6", fontSize: 11 }} />
        <Bar dataKey="count" maxBarSize={54} isAnimationActive={false}>
          {counts.map(({ label }) => <Cell key={label} fill={color[label]} />)}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}
