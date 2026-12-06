import { create } from 'zustand';
import type {
  DatasetCommitResponse,
  DatasetUploadResponse,
  MappingConfig,
  MappingConfirmResponse,
  MappingSuggestResponse,
  RedactionPreviewResponse,
  RedactionRuleConfig,
} from '@/lib/api/datasets';

export type ImportStep = 1 | 2 | 3 | 4;

interface ImportWizardState {
  step: ImportStep;
  dataset: DatasetUploadResponse | null;
  suggest: MappingSuggestResponse | null;
  mapping: MappingConfig | null;
  preview: MappingConfirmResponse | null;
  redactionRules: RedactionRuleConfig[] | null;
  redactionPreview: RedactionPreviewResponse | null;
  sampleMode: 'full' | 'random';
  sampleSize: number;
  commitResult: DatasetCommitResponse | null;
  setStep: (step: ImportStep) => void;
  setUploaded: (dataset: DatasetUploadResponse, suggest: MappingSuggestResponse) => void;
  setMapping: (mapping: MappingConfig) => void;
  setPreview: (preview: MappingConfirmResponse) => void;
  setRedactionRules: (rules: RedactionRuleConfig[]) => void;
  setRedactionPreview: (preview: RedactionPreviewResponse | null) => void;
  setSampleMode: (mode: 'full' | 'random') => void;
  setSampleSize: (size: number) => void;
  setCommitResult: (result: DatasetCommitResponse) => void;
  reset: () => void;
}

const initialState = {
  step: 1 as ImportStep,
  dataset: null,
  suggest: null,
  mapping: null,
  preview: null,
  redactionRules: null,
  redactionPreview: null,
  sampleMode: 'full' as const,
  sampleSize: 2000,
  commitResult: null,
};

export const useImportStore = create<ImportWizardState>((set) => ({
  ...initialState,
  setStep: (step) => set({ step }),
  setUploaded: (dataset, suggest) =>
    set({
      dataset,
      suggest,
      mapping: suggest.mapping,
      preview: null,
      redactionPreview: null,
      commitResult: null,
    }),
  setMapping: (mapping) => set({ mapping }),
  setPreview: (preview) => set({ preview }),
  setRedactionRules: (redactionRules) => set({ redactionRules }),
  setRedactionPreview: (redactionPreview) => set({ redactionPreview }),
  setSampleMode: (sampleMode) => set({ sampleMode }),
  setSampleSize: (sampleSize) => set({ sampleSize }),
  setCommitResult: (commitResult) => set({ commitResult }),
  reset: () => set(initialState),
}));
