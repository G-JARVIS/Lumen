/**
 * Model Health (read-only, demo account only: ADR-0019). Versions, drift and live accuracy change in
 * the background (retrains, the monitoring schedule), so those refresh while the page is open.
 * Stored evaluations never change for a version.
 */
import { keepPreviousData, useQuery } from '@tanstack/react-query';

import { api, unwrap } from '../api/client';
import type { components } from '../api/schema';
import { qk } from './keys';

type S = components['schemas'];
export type ModelSummary = S['ModelSummaryResponse'];
export type ModelDetail = S['ModelDetailResponse'];
export type ModelHistory = S['ModelHistoryResponse'];
export type ModelHistoryEntry = S['ModelHistoryEntryResponse'];
export type ModelDrift = S['ModelDriftResponse'];
export type OnlineAccuracy = S['OnlineAccuracyResponse'];
export type ConfidenceHistogram = S['ConfidenceHistogramResponse'];
export type ModelCalibration = S['CalibrationResponse'];
export type ModelEvaluation = S['ModelEvaluationResponse'];
export type AuditLog = S['AuditLogResponse'];
export type AuditEntry = S['AuditEntryResponse'];
export type EvaluationSplit = 'validation' | 'final_test';

const LIVE = { staleTime: 5_000, refetchInterval: 30_000 } as const;
const STORED = { staleTime: 5 * 60_000, placeholderData: keepPreviousData } as const;

export function useModels() {
  return useQuery({
    queryKey: qk.modelHealth.models,
    queryFn: ({ signal }) => unwrap(api.GET('/api/v1/admin/models', { signal })),
    ...LIVE,
  });
}

export function useAuditLog() {
  return useQuery({
    queryKey: qk.modelHealth.audit,
    queryFn: ({ signal }) =>
      unwrap(api.GET('/api/v1/admin/audit', { params: { query: { limit: 50 } }, signal })),
    ...LIVE,
  });
}

export function useModelDetail(name: string | null) {
  return useQuery({
    queryKey: qk.modelHealth.report(name ?? '', 'detail'),
    queryFn: ({ signal }) =>
      unwrap(
        api.GET('/api/v1/admin/models/{name}', { params: { path: { name: name ?? '' } }, signal }),
      ),
    enabled: name !== null,
  });
}

export function useModelHistory(name: string) {
  return useQuery({
    queryKey: qk.modelHealth.report(name, 'history'),
    queryFn: ({ signal }) =>
      unwrap(
        api.GET('/api/v1/admin/models/{name}/history', { params: { path: { name } }, signal }),
      ),
    ...LIVE,
  });
}

export function useModelDrift(name: string) {
  return useQuery({
    queryKey: qk.modelHealth.report(name, 'drift'),
    queryFn: ({ signal }) =>
      unwrap(api.GET('/api/v1/admin/models/{name}/drift', { params: { path: { name } }, signal })),
    ...LIVE,
  });
}

export function useOnlineAccuracy(name: string) {
  return useQuery({
    queryKey: qk.modelHealth.report(name, 'online-accuracy'),
    queryFn: ({ signal }) =>
      unwrap(
        api.GET('/api/v1/admin/models/{name}/online-accuracy', {
          params: { path: { name } },
          signal,
        }),
      ),
    ...LIVE,
  });
}

export function useConfidenceHistogram(name: string) {
  return useQuery({
    queryKey: qk.modelHealth.report(name, 'confidence'),
    queryFn: ({ signal }) =>
      unwrap(
        api.GET('/api/v1/admin/models/{name}/confidence', { params: { path: { name } }, signal }),
      ),
    ...LIVE,
  });
}

/** `version` is the registry version; without it the API answers for the live one. */
export function useModelCalibration(name: string, version?: string) {
  return useQuery({
    queryKey: qk.modelHealth.report(name, 'calibration', version),
    queryFn: ({ signal }) =>
      unwrap(
        api.GET('/api/v1/admin/models/{name}/calibration', {
          params: { path: { name }, query: { version } },
          signal,
        }),
      ),
    ...STORED,
  });
}

export function useModelEvaluation(name: string, split: EvaluationSplit, version?: string) {
  return useQuery({
    queryKey: qk.modelHealth.report(name, `evaluation-${split}`, version),
    queryFn: ({ signal }) =>
      unwrap(
        api.GET('/api/v1/admin/models/{name}/evaluation', {
          params: { path: { name }, query: { version, split } },
          signal,
        }),
      ),
    ...STORED,
  });
}
