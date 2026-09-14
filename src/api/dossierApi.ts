import { MatchResult } from '../types';

export async function createDossier(result: MatchResult): Promise<{ id: string; result: MatchResult }> {
  return { id: `demo-${Date.now()}`, result };
}
