import { Area, AreaChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Ch2Product } from '../types';

export function SpectralChart({ product }: { product: Ch2Product | null }) {
  const spec = product?.spectral;
  if (!spec || !spec.available || !spec.points?.length) {
    return (
      <div className="empty-inline">
        <b>No real IIRS spectral cube ingested yet</b>
        <span>
          Upload a Chandrayaan-2 IIRS Level-1/2 PDS4 cube (<code>.xml</code> + <code>.qub/.img/.tif</code>) or reflectance{' '}
          <code>.csv</code> from ISRO PRADAN to plot the real 0.8–5.0 µm signature and OH/H₂O band depths.
        </span>
      </div>
    );
  }

  return (
    <div>
      <div className="spectral-meta">
        <span><b>{spec.band_count}</b> bands</span>
        <span><b>{spec.wavelength_min_nm}–{spec.wavelength_max_nm}</b> nm</span>
        {spec.band_depths?.mafic_1um != null && <span>1.0 µm mafic BD <b>{(spec.band_depths.mafic_1um * 100).toFixed(1)}%</b></span>}
        {spec.band_depths?.pyroxene_2um != null && <span>2.0 µm px BD <b>{(spec.band_depths.pyroxene_2um * 100).toFixed(1)}%</b></span>}
        {spec.band_depths?.oh_h2o_3um != null && <span>2.85 µm OH/H₂O BD <b>{(spec.band_depths.oh_h2o_3um * 100).toFixed(1)}%</b></span>}
      </div>
      <div style={{ width: '100%', height: 185, marginTop: 12 }}>
        <ResponsiveContainer>
          <AreaChart data={spec.points} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
            <CartesianGrid stroke="#202a36" strokeDasharray="3 3" />
            <XAxis
              dataKey="wavelength_nm"
              stroke="#718093"
              tick={{ fontSize: 10, fill: '#718093' }}
              tickFormatter={(v) => `${Math.round(Number(v))}`}
            />
            <YAxis stroke="#718093" tick={{ fontSize: 10, fill: '#718093' }} />
            <Tooltip
              contentStyle={{ background: '#0e131c', border: '1px solid #2c3948', fontSize: 11 }}
              labelFormatter={(v) => `${v} nm`}
            />
            <ReferenceLine x={1000} stroke="#62d8f6" strokeDasharray="2 2" />
            <ReferenceLine x={2000} stroke="#a78bfa" strokeDasharray="2 2" />
            <ReferenceLine x={2850} stroke="#62e0bd" strokeDasharray="2 2" />
            <Area type="monotone" dataKey="reflectance" stroke="#f5b851" fill="#f5b85124" strokeWidth={2} />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
