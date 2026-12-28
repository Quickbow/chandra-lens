import { useState } from 'react';
import { MatchPoint, MatchRun } from '../types';
import { resolveFileUrl } from '../api/client';

interface MatchCanvasProps {
  run: MatchRun;
  showInliers: boolean;
  showOutliers: boolean;
  maxLines?: number;
}

export function MatchCanvas({ run, showInliers, showOutliers, maxLines = 120 }: MatchCanvasProps) {
  const [hovered, setHovered] = useState<MatchPoint | null>(null);
  const srcUrl = resolveFileUrl(run.ch2_preview_url);
  const refUrl = resolveFileUrl(run.ref_preview_url);

  const visibleMatches = (run.matches || [])
    .filter((m) => (m.inlier ? showInliers : showOutliers))
    .slice(0, maxLines);

  // Two side-by-side normalized panels: left is [0..500], gap [500..520], right is [520..1020]
  const W = 1020;
  const H = 420;
  const panelW = 500;
  const rightX = 520;

  return (
    <div className="match-canvas-wrap">
      <div className="match-canvas-labels">
        <span>CHANDRA-2 · {run.site_name}</span>
        <span className="muted">
          {run.model_label} · {run.inlier_matches}/{run.raw_matches} inliers
          {run.rmse_px !== null ? ` · RMSE ${run.rmse_px} px` : ''}
          {run.rmse_m !== null ? ` (${run.rmse_m} m)` : ''}
        </span>
        <span>REF · {run.ref_label}</span>
      </div>
      <svg className="match-canvas-svg" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="xMidYMid meet">
        <rect x={0} y={0} width={panelW} height={H} fill="#080d12" />
        <rect x={rightX} y={0} width={panelW} height={H} fill="#080d12" />
        {srcUrl && (
          <image
            href={srcUrl}
            x={0}
            y={0}
            width={panelW}
            height={H}
            preserveAspectRatio="xMidYMid slice"
          />
        )}
        {refUrl && (
          <image
            href={refUrl}
            x={rightX}
            y={0}
            width={panelW}
            height={H}
            preserveAspectRatio="xMidYMid slice"
          />
        )}
        <rect x={0} y={0} width={panelW} height={H} fill="none" stroke="#2c3948" strokeWidth={1.5} />
        <rect x={rightX} y={0} width={panelW} height={H} fill="none" stroke="#2c3948" strokeWidth={1.5} />

        {visibleMatches.map((m, idx) => {
          const x1 = m.x1_norm * panelW;
          const y1 = m.y1_norm * H;
          const x2 = rightX + m.x2_norm * panelW;
          const y2 = m.y2_norm * H;
          const isHov = hovered === m;
          const color = m.inlier ? (isHov ? '#ffffff' : '#62e0bd') : '#f28e8e';
          return (
            <g
              key={idx}
              style={{ cursor: 'crosshair' }}
              onMouseEnter={() => setHovered(m)}
              onMouseLeave={() => setHovered(null)}
            >
              <line
                x1={x1}
                y1={y1}
                x2={x2}
                y2={y2}
                stroke={color}
                strokeWidth={isHov ? 2.4 : m.inlier ? 1.0 : 0.8}
                strokeOpacity={isHov ? 1 : m.inlier ? 0.65 : 0.35}
                strokeDasharray={m.inlier ? undefined : '4 3'}
              />
              <circle cx={x1} cy={y1} r={isHov ? 4.5 : 2.5} fill={color} />
              <circle cx={x2} cy={y2} r={isHov ? 4.5 : 2.5} fill={color} />
            </g>
          );
        })}
      </svg>
      <div className="match-canvas-footer">
        <span>
          <i className="dot-inlier" /> Verified inliers ({run.matches?.filter((m) => m.inlier).length ?? 0} shown)
          &nbsp;&nbsp;
          <i className="dot-outlier" /> Rejected outliers ({run.matches?.filter((m) => !m.inlier).length ?? 0} shown)
        </span>
        <span className="mono">
          {hovered
            ? `Tie point (${hovered.x1}, ${hovered.y1}) ↔ (${hovered.x2}, ${hovered.y2}) · ${
                hovered.inlier ? 'INLIER' : 'OUTLIER'
              }${hovered.error_px !== null ? ` · err ${hovered.error_px} px` : ''}`
            : 'Hover any tie point to inspect exact pixel coordinates & reprojection error'}
        </span>
      </div>
    </div>
  );
}
