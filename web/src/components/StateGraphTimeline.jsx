const COLORS = ["#15181c", "#3679bd", "#1f8f1f", "#b86200", "#5e3c99", "#158484"];

export default function StateGraphTimeline({
  graph,
  durationS,
  currentTimeS,
  onSeek,
}) {
  const maxEventT = (graph.transformations || []).reduce((m, t) => Math.max(m, t.t_s), 0);
  const totalS = Math.max(durationS || 0, maxEventT, 1);

  const width = 920;
  const padX = 34;
  const innerW = width - padX * 2;
  const nodes = [...(graph.nodes || [])].sort((a, b) => a.frame - b.frame || a.id - b.id);
  const events = [...(graph.transformations || [])].sort((a, b) => a.t_s - b.t_s);

  const laneHeight = 26;
  const topY = 28;
  const visibleNodes = nodes.slice(0, 12);
  const height = Math.max(120, topY + Math.max(1, visibleNodes.length) * laneHeight + 34);
  const xForTime = (t) => padX + (Math.min(Math.max(t, 0), totalS) / totalS) * innerW;

  return (
    <div className="card">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 8 }}>
        <span className="section-kicker">TIPO State Graph (click event to seek)</span>
        <span className="mono" style={{ fontSize: 12, color: "var(--muted)" }}>
          {nodes.length} nodes · {events.length} transformations
        </span>
      </div>
      <div style={{ overflowX: "auto" }}>
        <svg viewBox={`0 0 ${width} ${height}`} style={{ width: "100%", minWidth: 620, display: "block" }}>
          <line x1={padX} y1={height - 22} x2={width - padX} y2={height - 22} stroke="#c9cdd2" />
          {[0, 0.25, 0.5, 0.75, 1].map((frac) => {
            const tx = padX + frac * innerW;
            const sec = (totalS * frac).toFixed(1);
            return (
              <g key={frac}>
                <line x1={tx} y1={height - 26} x2={tx} y2={height - 18} stroke="#9aa0a7" />
                <text x={tx} y={height - 6} textAnchor="middle" fontSize="10" fontFamily="monospace" fill="#646b74">
                  {sec}s
                </text>
              </g>
            );
          })}

          {visibleNodes.map((node, idx) => {
            const y = topY + idx * laneHeight;
            const color = COLORS[node.id % COLORS.length];
            const firstEvent = events.find((e) => e.post_ids.includes(node.id));
            const startT = firstEvent ? firstEvent.t_s : 0;
            const endEvent = events.find((e) => e.pre_ids.includes(node.id));
            const endT = endEvent ? endEvent.t_s : totalS;
            return (
              <g key={`${node.id}-${node.frame}`}>
                <line
                  x1={xForTime(startT)}
                  y1={y}
                  x2={xForTime(endT)}
                  y2={y}
                  stroke={color}
                  strokeWidth="3.5"
                  strokeLinecap="round"
                />
                <circle cx={xForTime(startT)} cy={y} r="4.5" fill={color} />
                <text x={xForTime(startT) + 8} y={y - 6} fontSize="11" fill="#15181c">
                  #{node.id} {node.name}
                </text>
              </g>
            );
          })}

          {events.map((ev, idx) => {
            const cx = xForTime(ev.t_s);
            const cy = height - 22;
            return (
              <g key={`${ev.frame}-${idx}`} style={{ cursor: "pointer" }} onClick={() => onSeek?.(ev.t_s)}>
                <line x1={cx} y1={14} x2={cx} y2={cy} stroke="#e1e3e6" strokeDasharray="3 3" />
                <rect
                  x={cx - 5}
                  y={cy - 5}
                  width="10"
                  height="10"
                  rx="2"
                  fill="#15181c"
                />
                <text
                  x={cx}
                  y={12}
                  textAnchor="middle"
                  fontSize="11"
                  fontStyle="italic"
                  fontFamily="Georgia, serif"
                  fill="#3b4148"
                >
                  {ev.action} ({ev.t_s.toFixed(1)}s)
                </text>
              </g>
            );
          })}

          <line
            x1={xForTime(currentTimeS)}
            y1={8}
            x2={xForTime(currentTimeS)}
            y2={height - 18}
            stroke="#3679bd"
            strokeWidth="1.8"
          />
        </svg>
      </div>
    </div>
  );
}
