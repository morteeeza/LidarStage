import React, { useState, useEffect } from 'react';
import { Info } from 'lucide-react';
import { ParamTooltip } from './Tooltip';
import { PARAM_SPECS } from './paramSpecs';

interface ParamLabelProps {
  specKey?: string;
  label?: string;
  unit?: string;
  rightText?: string;
  className?: string;
}

export const ParamLabel: React.FC<ParamLabelProps> = ({
  specKey,
  label,
  unit,
  rightText,
  className = '',
}) => {
  const spec = specKey ? PARAM_SPECS[specKey] : undefined;
  const resolvedLabel = label ?? spec?.label ?? specKey ?? '';
  const resolvedUnit = unit ?? spec?.unit;

  return (
    <div className={`flex items-center justify-between gap-2 text-[11px] mb-1 ${className}`}>
      <span className="flex items-center gap-1.5 font-medium text-[#A9B1BC] truncate">
        <span className="truncate">{resolvedLabel}</span>
        {resolvedUnit && (
          <span className="text-[10px] font-mono text-[#707A88]">({resolvedUnit})</span>
        )}
        {spec && (
          <Info className="w-3 h-3 text-[#5A6474] hover:text-[#0696D7] shrink-0 transition-colors" />
        )}
      </span>
      {rightText !== undefined && (
        <span className="font-mono text-[11px] text-[#ECEFF4] shrink-0">{rightText}</span>
      )}
    </div>
  );
};

interface NumericFieldProps {
  specKey?: string;
  label?: string;
  value: number;
  onCommit: (val: number) => void;
  min?: number;
  max?: number;
  step?: number;
  unit?: string;
  decimals?: number;
  disabled?: boolean;
  hideLabel?: boolean;
  className?: string;
}

/**
 * Buffered CAD numeric field:
 * - Preserves typed partial values ('', '-', '0.') cleanly during typing so entering 0 never snaps back.
 * - Commits valid clamped numeric values on Enter, blur, or stepper arrows.
 */
export const NumericField: React.FC<NumericFieldProps> = ({
  specKey,
  label,
  value,
  onCommit,
  min,
  max,
  step = 0.01,
  unit,
  decimals,
  disabled = false,
  hideLabel = false,
  className = '',
}) => {
  const spec = specKey ? PARAM_SPECS[specKey] : undefined;
  const minVal = min ?? spec?.min;
  const maxVal = max ?? spec?.max;
  const stepVal = step ?? spec?.step ?? 0.01;

  const formatNum = (v: number) => {
    if (!Number.isFinite(v)) return '0';
    if (decimals !== undefined) return v.toFixed(decimals);
    return Number.isInteger(v) ? String(v) : String(Number(v.toFixed(4)));
  };

  const [draft, setDraft] = useState<string>(() => formatNum(value));
  const [focused, setFocused] = useState(false);

  useEffect(() => {
    if (!focused) {
      setDraft(formatNum(value));
    }
  }, [value, focused, decimals]);

  const commitValue = (rawStr: string) => {
    const trimmed = rawStr.trim();
    if (trimmed === '' || trimmed === '-' || trimmed === '.') {
      setDraft(formatNum(value));
      return;
    }
    const parsed = Number(trimmed);
    if (!Number.isFinite(parsed)) {
      setDraft(formatNum(value));
      return;
    }
    let clamped = parsed;
    if (minVal !== undefined) clamped = Math.max(minVal, clamped);
    if (maxVal !== undefined) clamped = Math.min(maxVal, clamped);
    setDraft(formatNum(clamped));
    if (Math.abs(clamped - value) > 1e-9 || Object.is(clamped, 0) !== Object.is(value, 0)) {
      onCommit(clamped);
    }
  };

  const content = (
    <div className={className}>
      {!hideLabel && <ParamLabel specKey={specKey} label={label} unit={unit} />}
      <input
        type="number"
        step={stepVal}
        min={minVal}
        max={maxVal}
        disabled={disabled}
        value={draft}
        onFocus={() => setFocused(true)}
        onChange={(e) => {
          setDraft(e.target.value);
        }}
        onBlur={() => {
          setFocused(false);
          commitValue(draft);
        }}
        onKeyDown={(e) => {
          if (e.key === 'Enter') {
            commitValue(draft);
            (e.currentTarget as HTMLInputElement).blur();
          } else if (e.key === 'Escape') {
            setDraft(formatNum(value));
            (e.currentTarget as HTMLInputElement).blur();
          }
        }}
        className="cad-input"
      />
    </div>
  );

  return specKey ? (
    <ParamTooltip specKey={specKey} className={className}>
      {content}
    </ParamTooltip>
  ) : (
    content
  );
};

interface SliderFieldProps {
  specKey?: string;
  label?: string;
  value: number;
  onChange: (val: number) => void;
  min?: number;
  max?: number;
  step?: number;
  unit?: string;
  formatValue?: (val: number) => string;
  disabled?: boolean;
  className?: string;
}

export const SliderField: React.FC<SliderFieldProps> = ({
  specKey,
  label,
  value,
  onChange,
  min,
  max,
  step,
  unit,
  formatValue,
  disabled = false,
  className = '',
}) => {
  const spec = specKey ? PARAM_SPECS[specKey] : undefined;
  const minVal = min ?? spec?.min ?? 0;
  const maxVal = max ?? spec?.max ?? 1;
  const stepVal = step ?? spec?.step ?? 0.01;
  const resolvedUnit = unit ?? spec?.unit;
  const display = formatValue
    ? formatValue(value)
    : `${Number.isInteger(stepVal) ? Math.round(value) : value.toFixed(stepVal < 0.01 ? 3 : 2)}${resolvedUnit ? ` ${resolvedUnit}` : ''}`;

  return (
    <ParamTooltip specKey={specKey} className={className}>
      <div>
        <ParamLabel specKey={specKey} label={label} unit={resolvedUnit} rightText={display} />
        <input
          type="range"
          min={minVal}
          max={maxVal}
          step={stepVal}
          disabled={disabled}
          value={Number.isFinite(value) ? value : minVal}
          onChange={(e) => onChange(parseFloat(e.target.value))}
          className="cad-slider"
        />
      </div>
    </ParamTooltip>
  );
};

interface ToggleFieldProps {
  specKey?: string;
  label?: string;
  checked: boolean;
  onChange: (val: boolean) => void;
  disabled?: boolean;
  subtitle?: string;
  className?: string;
}

export const ToggleField: React.FC<ToggleFieldProps> = ({
  specKey,
  label,
  checked,
  onChange,
  disabled = false,
  subtitle,
  className = '',
}) => {
  const spec = specKey ? PARAM_SPECS[specKey] : undefined;
  const resolvedLabel = label ?? spec?.label ?? specKey ?? '';

  return (
    <ParamTooltip specKey={specKey} className={className}>
      <label
        className={`flex items-center justify-between gap-3 px-2.5 py-1.5 rounded-[3px] border transition-colors ${
          disabled ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'
        } ${
          checked
            ? 'bg-[#1D2832] border-[#265D7A]'
            : 'bg-[#171A1E] border-[#2C313A] hover:border-[#39404B]'
        }`}
      >
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span className="text-[12px] font-medium text-[#ECEFF4] truncate">
              {resolvedLabel}
            </span>
            {spec && <Info className="w-3 h-3 text-[#5A6474] shrink-0" />}
          </div>
          {subtitle && (
            <div className="text-[10.5px] text-[#707A88] truncate">{subtitle}</div>
          )}
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={checked}
          disabled={disabled}
          onClick={(e) => {
            e.preventDefault();
            if (!disabled) onChange(!checked);
          }}
          className={`relative inline-flex h-4.5 w-8 shrink-0 items-center rounded-[2px] border transition-colors ${
            checked
              ? 'bg-[#0696D7] border-[#18A8E8]'
              : 'bg-[#2A2F37] border-[#424955]'
          }`}
        >
          <span
            className={`inline-block h-3 w-3 rounded-[1px] bg-[#ECEFF4] transition-transform ${
              checked ? 'translate-x-4' : 'translate-x-0.5'
            }`}
          />
        </button>
      </label>
    </ParamTooltip>
  );
};

interface SelectFieldProps {
  specKey?: string;
  label?: string;
  value: string | number;
  options: { value: string | number; label: string }[];
  onChange: (val: string) => void;
  disabled?: boolean;
  className?: string;
}

export const SelectField: React.FC<SelectFieldProps> = ({
  specKey,
  label,
  value,
  options,
  onChange,
  disabled = false,
  className = '',
}) => {
  return (
    <ParamTooltip specKey={specKey} className={className}>
      <div>
        <ParamLabel specKey={specKey} label={label} />
        <select
          disabled={disabled}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className="cad-select"
        >
          {options.map((opt) => (
            <option key={String(opt.value)} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>
      </div>
    </ParamTooltip>
  );
};

interface SectionPanelProps {
  title: string;
  subtitle?: string;
  rightSlot?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}

export const SectionPanel: React.FC<SectionPanelProps> = ({
  title,
  subtitle,
  rightSlot,
  children,
  className = '',
}) => (
  <div className={`cad-panel flex flex-col ${className}`}>
    <div className="px-3.5 py-2.5 border-b border-[#2C313A] bg-[#20242B] flex items-center justify-between gap-2 rounded-t-[4px]">
      <div className="min-w-0">
        <div className="text-[11.5px] font-semibold uppercase tracking-[0.06em] text-[#ECEFF4] truncate">
          {title}
        </div>
        {subtitle && <div className="text-[11px] text-[#707A88] truncate">{subtitle}</div>}
      </div>
      {rightSlot}
    </div>
    <div className="p-3.5 space-y-3">{children}</div>
  </div>
);
