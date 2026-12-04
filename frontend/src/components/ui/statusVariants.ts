export type BadgeVariant = 'teal' | 'info' | 'warning' | 'error' | 'neutral';

export function getPhaseVariant(phase: string | null | undefined): BadgeVariant {
  if (!phase) return 'neutral';
  const normalized = phase.toLowerCase();
  if (normalized.includes('approved') || normalized.includes('nda')) return 'teal';
  if (normalized.includes('iii') || normalized.includes('phase 3')) return 'teal';
  if (normalized.includes('ii') || normalized.includes('phase 2')) return 'info';
  if (normalized.includes('terminated') || normalized.includes('hold')) return 'error';
  return 'neutral';
}

export function getSeverityVariant(severity: string): BadgeVariant {
  switch (severity.toUpperCase()) {
    case 'P0':
    case 'CRITICAL':
      return 'error';
    case 'P1':
    case 'HIGH':
      return 'warning';
    case 'P2':
      return 'info';
    default:
      return 'neutral';
  }
}
