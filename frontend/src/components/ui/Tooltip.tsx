import React, { useState, useRef, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { PARAM_SPECS, ParamSpec } from './paramSpecs';

interface TooltipProps {
  specKey?: string;
  title?: string;
  description?: string;
  range?: string;
  defaultValue?: string;
  children: React.ReactNode;
  className?: string;
}

export const ParamTooltip: React.FC<TooltipProps> = ({
  specKey,
  title,
  description,
  range,
  defaultValue,
  children,
  className = '',
}) => {
  const spec: ParamSpec | undefined = specKey ? PARAM_SPECS[specKey] : undefined;
  const resolvedTitle = title ?? spec?.label;
  const resolvedDesc = description ?? spec?.description;
  const resolvedRange = range ?? spec?.range;
  const resolvedDefault = defaultValue ?? spec?.defaultValue;

  const [open, setOpen] = useState(false);
  const [coords, setCoords] = useState<{ top: number; left: number; placement: 'top' | 'bottom' }>({
    top: 0,
    left: 0,
    placement: 'top',
  });
  const anchorRef = useRef<HTMLDivElement>(null);
  const timerRef = useRef<number | null>(null);

  const updatePosition = () => {
    const el = anchorRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const tooltipW = 288;
    const padding = 10;
    const placeBelow = rect.top < 145;
    let left = rect.left + rect.width / 2 - tooltipW / 2;
    left = Math.max(padding, Math.min(window.innerWidth - tooltipW - padding, left));
    const top = placeBelow ? rect.bottom + 6 : rect.top - 6;
    setCoords({ top, left, placement: placeBelow ? 'bottom' : 'top' });
  };

  const handleEnter = () => {
    if (!resolvedDesc && !resolvedRange) return;
    updatePosition();
    timerRef.current = window.setTimeout(() => {
      updatePosition();
      setOpen(true);
    }, 180);
  };

  const handleLeave = () => {
    if (timerRef.current) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    setOpen(false);
  };

  useEffect(() => {
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, []);

  if (!resolvedDesc && !resolvedRange) {
    return <div className={className}>{children}</div>;
  }

  return (
    <>
      <div
        ref={anchorRef}
        className={`relative ${className}`}
        onMouseEnter={handleEnter}
        onMouseLeave={handleLeave}
        onFocus={handleEnter}
        onBlur={handleLeave}
      >
        {children}
      </div>
      {open &&
        createPortal(
          <div
            role="tooltip"
            style={{
              position: 'fixed',
              top: coords.top,
              left: coords.left,
              width: 288,
              transform: coords.placement === 'top' ? 'translateY(-100%)' : 'translateY(0)',
              zIndex: 99999,
              pointerEvents: 'none',
              background: '#171A1F',
              border: '1px solid #4A5463',
              boxShadow: '0 8px 24px rgba(0, 0, 0, 0.55)',
              borderRadius: '4px',
              padding: '8px 10px',
            }}
          >
            {resolvedTitle && (
              <div className="flex items-center justify-between gap-2 pb-1 mb-1 border-b border-[#2C313A]">
                <span className="text-[11px] font-semibold tracking-wide text-[#ECEFF4]">
                  {resolvedTitle}
                </span>
                {resolvedDefault && (
                  <span className="text-[10px] font-mono text-[#707A88]">
                    def: {resolvedDefault}
                  </span>
                )}
              </div>
            )}
            {resolvedDesc && (
              <p className="text-[11px] leading-[1.4] text-[#B4BDC9] m-0">
                {resolvedDesc}
              </p>
            )}
            {resolvedRange && (
              <div className="mt-1.5 pt-1 border-t border-[#282D35] flex items-center justify-between gap-2 text-[10px]">
                <span className="uppercase tracking-wider text-[#707A88] font-semibold">Range</span>
                <span className="font-mono text-[#58BBE8] text-right">{resolvedRange}</span>
              </div>
            )}
          </div>,
          document.body
        )}
    </>
  );
};
