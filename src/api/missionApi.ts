import { missions } from '../data';
import { Mission } from '../types';

export async function listMissions(): Promise<Mission[]> {
  return missions;
}
