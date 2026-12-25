import { useEffect, useState } from 'react';

import { api, ApiError } from '@/lib/api';
import type { ReportPage } from '@/types';

export function usePage(reportId: number, pageIndex: number) {
  const [page, setPage] = useState<ReportPage | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let isCurrent = true; // a slow reply must not replace a page opened after it
    setPage(null);
    setError('');
    api.get<ReportPage>(`/reports/${reportId}/pages/${pageIndex}`)
      .then((loaded) => isCurrent && setPage(loaded))
      .catch((problem: ApiError) => isCurrent && setError(problem.message));
    return () => { isCurrent = false; };
  }, [reportId, pageIndex]);

  return { page, error };
}
