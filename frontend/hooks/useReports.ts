import { useCallback, useEffect, useState } from 'react';

import { api, ApiError } from '@/lib/api';
import type { Example, Report } from '@/types';

const CHECK_AGAIN_MS = 1500;

export function useReports() {
  const [reports, setReports] = useState<Report[] | null>(null);
  const [examples, setExamples] = useState<Example[]>([]);
  // We remember what was unticked, so that a report added later starts ticked.
  const [untickedIds, setUntickedIds] = useState<number[]>([]);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    try {
      const [newReports, newExamples] = await Promise.all([
        api.get<Report[]>('/reports'),
        api.get<Example[]>('/examples'),
      ]);
      setReports(newReports);
      setExamples(newExamples);
      setError('');
    } catch (problem) {
      setError((problem as ApiError).message);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    if (!reports?.some((report) => report.state === 'Loading')) return;
    const timer = setTimeout(load, CHECK_AGAIN_MS);
    return () => clearTimeout(timer);
  }, [reports, load]);

  const ready = (reports ?? []).filter((report) => report.state === 'Ready');
  const tickedIds = ready.map((report) => report.id).filter((id) => !untickedIds.includes(id));

  const toggle = (id: number) => {
    setUntickedIds((ids) => ids.includes(id) ? ids.filter((other) => other !== id) : [...ids, id]);
  };

  const tickAll = (ids: number[], isTicked: boolean) => {
    setUntickedIds((unticked) => {
      const others = unticked.filter((id) => !ids.includes(id));
      return isTicked ? others : [...others, ...ids];
    });
  };

  const remove = async (id: number) => {
    await api.delete(`/reports/${id}`);
    await load();
  };

  const mark = async (id: number, firstPage: number, lastPage: number, group: string) => {
    await api.post(`/reports/${id}/private-pages`, { first_page: firstPage, last_page: lastPage, group });
    await load();
  };

  const upload = async (file: File, group: string, readers: string) => {
    const { is_new: isNew } = await api.upload(file, group, readers);
    await load();
    return isNew;
  };

  return {
    reports, examples, error, load,
    readyCount: ready.length, tickedIds,
    toggle, tickAll, remove, mark, upload,
  };
}
