import { coverOf } from '@/lib/cover';

export function Cover({ reportId, isLoading = false }: { reportId: number; isLoading?: boolean }) {
  return <span className={`cover ${coverOf(reportId)}${isLoading ? ' filling' : ''}`} aria-hidden="true" />;
}
