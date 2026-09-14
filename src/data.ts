import { DemoSite, MatchResult, Mission } from './types';

export const missions: Mission[] = [
  { id: 'ohrc', shortName: 'OHRC', name: 'Chandrayaan-2 Orbiter High Resolution Camera', agency: 'ISRO', instrument: 'OHRC', resolution: '0.28 m/px', modality: 'Panchromatic', description: 'Sub-metre stereo context for boulders, rims, and landing-site scale detail.', color: '#62d8f6', archiveUrl: 'https://chmapbrowse.issdc.gov.in/', archiveLabel: 'ISSDC CHMAP Browse', accessNote: 'ISRO registration/login required for downloads' },
  { id: 'tmc2', shortName: 'TMC-2', name: 'Terrain Mapping Camera 2', agency: 'ISRO', instrument: 'TMC-2', resolution: '5 m/px', modality: 'Stereo pushbroom', description: 'Regional terrain mapping with reliable topographic context.', color: '#a78bfa', archiveUrl: 'https://chmapbrowse.issdc.gov.in/', archiveLabel: 'ISSDC CHMAP Browse', accessNote: 'ISRO registration/login required for downloads' },
  { id: 'iirs', shortName: 'IIRS', name: 'Imaging Infrared Spectrometer', agency: 'ISRO', instrument: 'IIRS', resolution: '80 m/px', modality: 'Hyperspectral', description: 'Mineral and compositional fingerprints across the 0.8–5.0 µm range.', color: '#f5b851', archiveUrl: 'https://chmapbrowse.issdc.gov.in/', archiveLabel: 'ISSDC CHMAP Browse', accessNote: 'ISRO registration/login required for downloads' },
  { id: 'lro', shortName: 'LRO NAC', name: 'Lunar Reconnaissance Orbiter Narrow Angle Camera', agency: 'NASA', instrument: 'NAC', resolution: '0.5–2 m/px', modality: 'Panchromatic', description: 'Geometric reference layer for validation and precision tie points.', color: '#f28e8e', archiveUrl: 'https://lroc.im-ldi.com/images/downloads/', archiveLabel: 'LROC Image Downloads', accessNote: 'Public LROC downloads and QuickMap reference' },
  { id: 'kaguya', shortName: 'Kaguya', name: 'SELENE / Kaguya Terrain Camera', agency: 'JAXA', instrument: 'Terrain Camera', resolution: '10 m/px', modality: 'Stereo optical', description: 'Global stereo coverage for cross-mission terrain context.', color: '#62e0bd', archiveUrl: 'https://darts.isas.jaxa.jp/en/missions/kaguya', archiveLabel: 'JAXA DARTS Kaguya Archive', accessNote: 'JAXA archive access; USGS products are also available' },
];

const image = (seed: string) => `https://images.unsplash.com/photo-${seed}?auto=format&fit=crop&w=900&q=80`;
export const sites: DemoSite[] = [
  { id: 'ch3', name: 'Chandrayaan-3 Landing Region', subtitle: 'South polar highlands', terrain: 'Cratered highland', coordinates: { latitude: -69.373, longitude: 32.312 }, confidence: 96.4, imageUrl: image('1534791547706-1b7c2e4a4a3f'), description: 'A rugged highland scene selected for the SIH demonstration.' },
  { id: 'crater', name: 'Fresh Impact Crater', subtitle: 'Young ejecta system', terrain: 'Impact crater', coordinates: { latitude: 14.2, longitude: 27.8 }, confidence: 94.1, imageUrl: image('1446776811953-b23d57bd21aa'), description: 'Bright ejecta and a crisp rim create a strong multi-scale signature.' },
  { id: 'boulder', name: 'Boulder Field', subtitle: 'Rugged mare edge', terrain: 'Boulder field', coordinates: { latitude: -5.2, longitude: 41.8 }, confidence: 92.7, imageUrl: image('1451187580459-43490279c0fa'), description: 'A dense field of rocks used to test high-resolution feature matching.' },
  { id: 'shadow', name: 'Permanently Shadowed Region', subtitle: 'Polar illumination study', terrain: 'Shadowed terrain', coordinates: { latitude: -88.1, longitude: 15.6 }, confidence: 91.8, imageUrl: image('1516339901601-2e1b62dc0c45'), description: 'A low-light polar site that tests illumination invariance.' },
  { id: 'tycho', name: 'Tycho Crater', subtitle: 'Central peak complex', terrain: 'Large crater', coordinates: { latitude: -43.3, longitude: -11.2 }, confidence: 97.2, imageUrl: image('1502134249126-9f3755a50d78'), description: 'A globally recognizable crater with a dramatic ray system.' },
];

export const defaultResult: MatchResult = {
  location: sites[0].coordinates, siteName: sites[0].name, overallConfidence: 94.8,
  matchedFeatures: 1284, reliableMatches: 1097, meanError: 3.8,
  observations: missions.map((mission, index) => ({
    id: `${mission.id}-obs`, missionId: mission.id, imageUrl: sites[0].imageUrl,
    resolution: mission.resolution, sunElevation: [42.7, 18.3, 61.2, 35.1, 27.8][index],
    sunAzimuth: [138.4, 91.7, 210.1, 172.2, 84.6][index],
    confidence: [98.2, 94.7, 87.3, 99.1, 91.5][index],
  })),
};
