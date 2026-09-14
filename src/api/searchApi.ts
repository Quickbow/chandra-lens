import { defaultResult, sites } from '../data';
import { LunarCoordinate, MatchResult } from '../types';

export async function searchCoordinates(coordinates: LunarCoordinate, siteName = 'Custom lunar location'): Promise<MatchResult> {
  await new Promise((resolve) => setTimeout(resolve, 850));
  return { ...defaultResult, location: coordinates, siteName };
}

export async function getResult(): Promise<MatchResult> {
  await new Promise((resolve) => setTimeout(resolve, 180));
  return defaultResult;
}

export function getSite(id: string) {
  return sites.find((site) => site.id === id) ?? sites[0];
}
