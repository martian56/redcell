import { useId, useState, type FormEvent } from 'react';
import {
  roundHalfEvenOneDecimal,
  type CreateFindingInput,
  type Finding,
  type Severity,
  type UpdateFindingInput,
} from '@redcell/api-client';
import { Dialog } from '@/components/ui/Dialog';
import { Select } from '@/components/ui/Dropdown';
import { TextInput } from '@/components/ui/fields';
import { Button } from '@/components/ui/primitives';
import { toast } from '@/components/ui/toast';
import { useCreateFinding, useUpdateFinding } from '@/features/hooks';
import { errorDetail, errorStatus } from '@/lib/errors';
import { SEVERITIES } from '@/lib/format';

const SEVERITY_LABELS: Record<Severity, string> = {
  critical: 'Critical',
  high: 'High',
  medium: 'Medium',
  low: 'Low',
  info: 'Info',
};

export interface FindingFormDialogProps {
  open: boolean;
  onClose: () => void;
  sessionId: string | null;
  finding?: Finding | null;
  onSaved?: (finding: Finding) => void;
}

export function FindingFormDialog({
  open,
  onClose,
  sessionId,
  finding,
  onSaved,
}: FindingFormDialogProps) {
  return (
    <FindingFormModal
      key={open ? (finding?.id ?? `new-${sessionId ?? ''}`) : 'closed'}
      open={open}
      onClose={onClose}
      sessionId={sessionId}
      finding={finding ?? null}
      onSaved={onSaved}
    />
  );
}

interface FormValues {
  title: string;
  severity: Severity;
  cvss: string;
  cvssVector: string;
  cwe: string;
  location: string;
  description: string;
  remediation: string;
}

interface FormErrors {
  title?: string;
  severity?: string;
  cvss?: string;
  submit?: string;
}

function initialValues(finding: Finding | null): FormValues {
  if (!finding) {
    return {
      title: '',
      severity: 'medium',
      cvss: '',
      cvssVector: '',
      cwe: '',
      location: '',
      description: '',
      remediation: '',
    };
  }
  return {
    title: finding.title,
    severity: finding.severity,
    cvss: String(finding.cvss),
    cvssVector: finding.cvssVector ?? '',
    cwe: finding.cwe ?? '',
    location: finding.location,
    description: finding.description ?? '',
    remediation: finding.remediation ?? '',
  };
}

function parseCvssInput(raw: string, required: boolean): { value?: number; error?: string } {
  const trimmed = raw.trim();
  if (!trimmed) {
    if (required) return { error: 'Enter a CVSS score from 0.0 to 10.0.' };
    return {};
  }
  const num = Number(trimmed);
  if (!Number.isFinite(num) || num < 0 || num > 10) {
    return { error: 'Enter a CVSS score from 0.0 to 10.0.' };
  }
  return { value: roundHalfEvenOneDecimal(num) };
}

function buildUpdatePayload(finding: Finding, values: FormValues, cvssValue?: number): UpdateFindingInput {
  const input: UpdateFindingInput = {};
  const title = values.title.trim();
  const location = values.location.trim();
  const cvssVector = values.cvssVector.trim() || null;
  const cwe = values.cwe.trim() || null;
  const initialDescription = finding.description ?? '';
  const initialRemediation = finding.remediation ?? '';

  if (title !== finding.title) input.title = title;
  if (values.severity !== finding.severity) input.severity = values.severity;
  if (cvssValue !== undefined && cvssValue !== finding.cvss) input.cvss = cvssValue;
  if (cvssVector !== (finding.cvssVector ?? null)) input.cvssVector = cvssVector;
  if (cwe !== (finding.cwe ?? null)) input.cwe = cwe;
  if (location !== finding.location) input.location = location;
  if (values.description !== initialDescription) input.description = values.description.trim() || null;
  if (values.remediation !== initialRemediation) input.remediation = values.remediation.trim() || null;
  return input;
}

function FindingFormModal({
  open,
  onClose,
  sessionId,
  finding,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  sessionId: string | null;
  finding: Finding | null;
  onSaved?: (finding: Finding) => void;
}) {
  const editing = !!finding;
  const [values, setValues] = useState<FormValues>(() => initialValues(finding));
  const [errors, setErrors] = useState<FormErrors>({});
  const createM = useCreateFinding();
  const updateM = useUpdateFinding();
  const pending = createM.isPending || updateM.isPending;
  const formId = useId();
  const titleId = `${formId}-title`;
  const titleErrId = `${formId}-title-err`;
  const sevId = `${formId}-severity`;
  const sevErrId = `${formId}-severity-err`;
  const cvssId = `${formId}-cvss`;
  const cvssErrId = `${formId}-cvss-err`;
  const vectorId = `${formId}-vector`;
  const cweId = `${formId}-cwe`;
  const locId = `${formId}-location`;
  const descId = `${formId}-description`;
  const remId = `${formId}-remediation`;

  const setField = <K extends keyof FormValues>(key: K, value: FormValues[K]) => {
    setValues((prev) => ({ ...prev, [key]: value }));
    setErrors((prev) => {
      if (!prev.submit && !(key in prev)) return prev;
      const next = { ...prev, submit: undefined };
      if (key === 'title') next.title = undefined;
      if (key === 'severity') next.severity = undefined;
      if (key === 'cvss') next.cvss = undefined;
      return next;
    });
  };

  const submit = async () => {
    if (pending) return;

    const nextErrors: FormErrors = {};
    const title = values.title.trim();
    if (!title) nextErrors.title = 'Enter a finding title.';
    if (!SEVERITIES.includes(values.severity)) nextErrors.severity = 'Select a severity.';
    const cvssResult = parseCvssInput(values.cvss, editing);
    if (cvssResult.error) nextErrors.cvss = cvssResult.error;

    if (nextErrors.title || nextErrors.severity || nextErrors.cvss) {
      setErrors(nextErrors);
      return;
    }

    try {
      if (editing && finding) {
        const input = buildUpdatePayload(finding, values, cvssResult.value);
        if (Object.keys(input).length === 0) {
          onClose();
          return;
        }
        const updated = await updateM.mutateAsync({ id: finding.id, input });
        toast('Finding updated', 'success');
        onSaved?.(updated);
        onClose();
        return;
      }

      if (!sessionId) {
        setErrors({ submit: 'Select a session before creating a finding.' });
        return;
      }
      const input: CreateFindingInput = {
        title,
        severity: values.severity,
        ...(cvssResult.value !== undefined ? { cvss: cvssResult.value } : {}),
        cvssVector: values.cvssVector.trim() || null,
        cwe: values.cwe.trim() || null,
        location: values.location.trim(),
        description: values.description.trim() || null,
        remediation: values.remediation.trim() || null,
      };
      const created = await createM.mutateAsync({ sessionId, input });
      toast('Finding created', 'success');
      onSaved?.(created);
      onClose();
    } catch (err) {
      const vectorRefused = errorStatus(err) === 422 && !!values.cvssVector.trim();
      const msg =
        errorDetail(err) ??
        (vectorRefused ? 'Check the CVSS vector. It must be a complete v3.0 or v3.1 vector.' : 'Could not save the finding.');
      setErrors({ submit: msg });
      toast(msg, 'error');
    }
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    void submit();
  };

  const labelClass = 'font-mono text-[10px] uppercase tracking-[0.14em] text-faint';
  const errClass = 'text-[11px] text-accent-ink';

  return (
    <Dialog
      open={open}
      onClose={() => {
        if (!pending) onClose();
      }}
      title={editing ? 'Edit finding' : 'New finding'}
      width={560}
      footer={
        <>
          <Button disabled={pending} onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="primary"
            disabled={pending || (!editing && !sessionId)}
            aria-busy={pending}
            onClick={() => void submit()}
          >
            {pending ? 'Saving...' : editing ? 'Save changes' : 'Create finding'}
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={handleSubmit} noValidate className="flex flex-col gap-3">
        {errors.submit ? (
          <div
            role="alert"
            className="rounded-[var(--radius)] border border-accent/40 bg-accent-dim px-3 py-2 text-xs text-accent-ink"
          >
            {errors.submit}
          </div>
        ) : null}

        <div className="flex flex-col gap-1.5">
          <label htmlFor={titleId} className={labelClass}>
            Title
          </label>
          <TextInput
            id={titleId}
            value={values.title}
            onChange={(e) => setField('title', e.target.value)}
            placeholder="SQL injection in search endpoint"
            required
            aria-invalid={!!errors.title}
            aria-describedby={errors.title ? titleErrId : undefined}
            disabled={pending}
          />
          {errors.title ? (
            <span id={titleErrId} role="alert" className={errClass}>
              {errors.title}
            </span>
          ) : null}
        </div>

        <div className="grid grid-cols-2 gap-3 phone:grid-cols-1">
          <div className="flex flex-col gap-1.5" role="group" aria-labelledby={sevId}>
            <span id={sevId} className={labelClass}>
              Severity
            </span>
            <div aria-invalid={!!errors.severity} aria-describedby={errors.severity ? sevErrId : undefined}>
              <Select
                value={values.severity}
                onChange={(v) => setField('severity', v)}
                disabled={pending}
                options={SEVERITIES.map((s) => ({ value: s, label: SEVERITY_LABELS[s] }))}
              />
            </div>
            {errors.severity ? (
              <span id={sevErrId} role="alert" className={errClass}>
                {errors.severity}
              </span>
            ) : null}
          </div>

          <div className="flex flex-col gap-1.5">
            <label htmlFor={cvssId} className={labelClass}>
              CVSS score
            </label>
            <TextInput
              id={cvssId}
              type="text"
              inputMode="decimal"
              value={values.cvss}
              onChange={(e) => setField('cvss', e.target.value)}
              placeholder={editing ? '0.0 - 10.0' : 'Auto from severity'}
              aria-invalid={!!errors.cvss}
              aria-describedby={errors.cvss ? cvssErrId : undefined}
              disabled={pending}
            />
            {errors.cvss ? (
              <span id={cvssErrId} role="alert" className={errClass}>
                {errors.cvss}
              </span>
            ) : null}
          </div>
        </div>

        <div className="flex flex-col gap-1.5">
          <label htmlFor={vectorId} className={labelClass}>
            CVSS vector
          </label>
          <TextInput
            id={vectorId}
            value={values.cvssVector}
            onChange={(e) => setField('cvssVector', e.target.value)}
            placeholder="CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"
            disabled={pending}
          />
        </div>

        <div className="grid grid-cols-2 gap-3 phone:grid-cols-1">
          <div className="flex flex-col gap-1.5">
            <label htmlFor={cweId} className={labelClass}>
              CWE
            </label>
            <TextInput
              id={cweId}
              value={values.cwe}
              onChange={(e) => setField('cwe', e.target.value)}
              placeholder="CWE-89"
              disabled={pending}
            />
          </div>

          <div className="flex flex-col gap-1.5">
            <label htmlFor={locId} className={labelClass}>
              Location
            </label>
            <TextInput
              id={locId}
              value={values.location}
              onChange={(e) => setField('location', e.target.value)}
              placeholder="/api/v2/search"
              disabled={pending}
            />
          </div>
        </div>

        <div className="flex flex-col gap-1.5">
          <label htmlFor={descId} className={labelClass}>
            Description
          </label>
          <textarea
            id={descId}
            className="textarea w-full min-w-0"
            rows={3}
            value={values.description}
            onChange={(e) => setField('description', e.target.value)}
            placeholder="Describe the issue and how it can be reproduced."
            disabled={pending}
          />
        </div>

        <div className="flex flex-col gap-1.5">
          <label htmlFor={remId} className={labelClass}>
            Remediation
          </label>
          <textarea
            id={remId}
            className="textarea w-full min-w-0"
            rows={3}
            value={values.remediation}
            onChange={(e) => setField('remediation', e.target.value)}
            placeholder="Outline steps to fix this issue."
            disabled={pending}
          />
        </div>
      </form>
    </Dialog>
  );
}
