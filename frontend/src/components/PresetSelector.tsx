import React from 'react';
import { Sliders } from 'lucide-react';
import { ParamTooltip } from './ui/Tooltip';

interface Props {
  presets: string[];
  activePreset: string;
  onSelect: (name: string) => void;
}

export const PresetSelector: React.FC<Props> = ({ presets, activePreset, onSelect }) => {
  return (
    <ParamTooltip
      title="Venue Configuration Preset"
      description="Loads a complete hardware, display, mount geometry, filter, and tracker baseline preset. Preserves your serial port and monitor routing."
      range={presets.length > 0 ? `${presets.length} presets available` : 'No presets loaded'}
      defaultValue="Exhibition"
    >
      <div className="flex items-center gap-1.5 bg-[#171A1E] border border-[#39404B] rounded-[3px] px-2 h-7">
        <Sliders className="w-3.5 h-3.5 text-[#0696D7] shrink-0" />
        <span className="text-[10.5px] uppercase tracking-wider text-[#707A88] font-semibold hidden xl:inline">
          Preset
        </span>
        <select
          aria-label="Configuration Preset"
          value={activePreset}
          onChange={(e) => onSelect(e.target.value)}
          className="bg-transparent text-[12px] font-medium text-[#ECEFF4] outline-none cursor-pointer pr-1 max-w-[230px]"
        >
          {presets.map((p) => (
            <option key={p} value={p} className="bg-[#1C1F24] text-[#ECEFF4]">
              {p}
            </option>
          ))}
        </select>
      </div>
    </ParamTooltip>
  );
};
