import { H3Info } from '../types';

export function H3HexMap({ h3, bgImageUrl }: { h3: H3Info; bgImageUrl?: string | null }) {
  if (!h3.available || !h3.polygons?.length) {
    return (
      <div className="empty-inline">
        <b>H3 hexagonal grid unavailable</b>
        <span>Install <code>h3</code> in the backend to visualize neighbor cells.</span>
      </div>
    );
  }

  const allLats = h3.polygons.flatMap((p) => p.boundary.map((b) => b[0]));
  const allLons = h3.polygons.flatMap((p) => p.boundary.map((b) => b[1]));
  const minLat = Math.min(...allLats);
  const maxLat = Math.max(...allLats);
  const minLon = Math.min(...allLons);
  const maxLon = Math.max(...allLons);
  const padLat = (maxLat - minLat) * 0.1 || 0.05;
  const padLon = (maxLon - minLon) * 0.1 || 0.05;

  const W = 420;
  const H = 260;
  const project = (lat: number, lon: number): [number, number] => {
    const x = ((lon - (minLon - padLon)) / (maxLon - minLon + 2 * padLon)) * W;
    const y = (1 - (lat - (minLat - padLat)) / (maxLat - minLat + 2 * padLat)) * H;
    return [x, y];
  };

  return (
    <div className="h3-map-wrap">
      <svg viewBox={`0 0 ${W} ${H}`} className="h3-svg" preserveAspectRatio="xMidYMid meet">
        <rect x={0} y={0} width={W} height={H} fill="#070c13" />
        {bgImageUrl && (
          <image href={bgImageUrl} x={0} y={0} width={W} height={H} preserveAspectRatio="xMidYMid slice" opacity={0.48} />
        )}
        {h3.polygons.map((poly) => {
          const pts = poly.boundary.map(([la, lo]) => project(la, lo).join(',')).join(' ');
          return (
            <polygon
              key={poly.cell}
              points={pts}
              fill={poly.is_center ? '#62d8f644' : '#62e0bd18'}
              stroke={poly.is_center ? '#62d8f6' : '#62e0bd88'}
              strokeWidth={poly.is_center ? 2 : 1}
            >
              <title>
                {poly.is_center ? 'CENTER ' : 'NEIGHBOR '}H3 {poly.cell} ({poly.center_lat}, {poly.center_lon})
              </title>
            </polygon>
          );
        })}
      </svg>
      <div className="h3-meta">
        <span>Center: <b>{h3.center_cell}</b></span>
        <span>Res {h3.resolution} · k={h3.k_ring} ({h3.cells.length} cells)</span>
        {h3.approx_lunar_edge_km != null && <span>~{h3.approx_lunar_edge_km} km lunar edge</span>}
        {h3.query_ms != null && <span>{h3.query_ms} ms</span>}
      </div>
    </div>
  );
}
