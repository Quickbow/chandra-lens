export interface LunarCoordinate { latitude: number; longitude: number; }
export interface Mission {
  id: string; shortName: string; name: string; agency: string; instrument: string;
  resolution: string; modality: string; description: string; color: string;
  archiveUrl: string; archiveLabel: string; accessNote: string;
}
export interface Observation {
  id: string; missionId: string; imageUrl: string; resolution: string;
  sunElevation: number; sunAzimuth: number; confidence: number;
}
export interface MatchResult {
  location: LunarCoordinate; siteName: string; overallConfidence: number;
  observations: Observation[]; matchedFeatures: number; reliableMatches: number; meanError: number;
}
export interface DemoSite {
  id: string; name: string; subtitle: string; terrain: string; coordinates: LunarCoordinate;
  confidence: number; imageUrl: string; description: string;
}
