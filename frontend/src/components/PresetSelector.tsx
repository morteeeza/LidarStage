import React from 'react';
import { Sliders, Sparkles } from 'lucide-react';

interface PresetSelectorProps {
  currentPreset: string;
  presets: string[];
  onSelectPreset: (name: string) => void;
}

export const PresetSelector: React.FC<PresetSelectorProps> = ({
  currentPreset,
  presets,
  onSelectPreset,
}) => {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
      <Sparkles size={14} color="var(--accent-cyan)" />
      <span style={{ fontSize: 11, color: 'var(--text-tertiary)', fontWeight: 600 }}>PRESET:</span>
      <div style={{ display: 'flex', gap: 4, backgroundColor: 'var(--bg-surface-active)', borderRadius: 6, padding: 2 }}>
        {presets.map((p) => {
          const isSelected = currentPreset === p;
          return (
            <button
              key={p}
              onClick={() => onSelectPreset(p)}
              style={{
                padding: '4px 10px',
                borderRadius: 4,
                fontSize: 11,
                fontWeight: isSelected ? 700 : 500,
                backgroundColor: isSelected ? 'var(--accent-cyan)' : 'transparent',
                color: isSelected ? '#000' : 'var(--text-secondary)',
                transition: 'all 0.15s ease',
              }}
            >
              {p}
            </button>
          );
        })}
      </div>
    </div>
  );
};
