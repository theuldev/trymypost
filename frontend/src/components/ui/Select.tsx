import { useState, useRef, useEffect, useId, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown } from "@/components/ui/icons";
import { cn } from "@/utils/cn";
import { useWorkspaceActive } from '@/features/workspace/WorkspaceContext';

export interface SelectOption {
  value: string;
  label: string;
  icon?: ReactNode;
  meta?: string;
}

export interface SelectProps {
  options: SelectOption[];
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  label?: string;
  error?: string;
  hint?: string;
  className?: string;
  disabled?: boolean;
  ariaLabel?: string;
  placement?: "top" | "bottom";
  compact?: boolean;
  /** "ghost" renders the trigger as a borderless row, like Linear's sidebar switchers. */
  variant?: "default" | "ghost";
}

export function Select({
  options,
  value,
  onChange,
  placeholder,
  label,
  error,
  hint,
  className,
  disabled,
  ariaLabel,
  placement = "bottom",
  compact = false,
  variant = "default",
}: SelectProps) {
  const ghost = variant === "ghost";
  const active = useWorkspaceActive();
  const [open, setIsOpen] = useState(false);
  const isOpen = open && active;
  useEffect(() => { if (!active) setIsOpen(false); }, [active]);
  const [activeIndex, setActiveIndex] = useState(() => Math.max(0, options.findIndex((option) => option.value === value)));
  const [dropdownStyle, setDropdownStyle] = useState<React.CSSProperties>({});
  const wrapperRef = useRef<HTMLDivElement>(null);
  const dropdownRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const generatedId = useId().replace(/:/g, "");
  const labelId = `select-label-${generatedId}`;
  const valueId = `select-value-${generatedId}`;
  const listboxId = `select-listbox-${generatedId}`;
  const hintId = `select-hint-${generatedId}`;
  const errorId = `select-error-${generatedId}`;

  const selected = options.find((option) => option.value === value);
  const selectedIndex = options.findIndex((option) => option.value === value);

  const chooseOption = (index: number) => {
    const option = options[index];
    if (!option) return;
    onChange(option.value);
    setIsOpen(false);
    triggerRef.current?.focus();
  };

  const handleTriggerKeyDown = (event: React.KeyboardEvent<HTMLButtonElement>) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const direction = event.key === "ArrowDown" ? 1 : -1;
      if (!isOpen) {
        setIsOpen(true);
        const start = selectedIndex < 0 ? (direction > 0 ? -1 : options.length) : selectedIndex;
        setActiveIndex(Math.max(0, Math.min(options.length - 1, start + direction)));
      } else {
        setActiveIndex((current) => Math.max(0, Math.min(options.length - 1, current + direction)));
      }
      return;
    }

    if (event.key === "Home" || event.key === "End") {
      event.preventDefault();
      setIsOpen(true);
      setActiveIndex(event.key === "Home" ? 0 : Math.max(0, options.length - 1));
      return;
    }

    if (event.key === "Enter" && isOpen) {
      event.preventDefault();
      chooseOption(activeIndex);
      return;
    }

    if (event.key === "Escape" && isOpen) {
      event.preventDefault();
      setIsOpen(false);
    }
  };

  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      const target = event.target as Node;
      if (
        wrapperRef.current &&
        !wrapperRef.current.contains(target) &&
        !dropdownRef.current?.contains(target)
      ) {
        setIsOpen(false);
      }
    };

    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  useEffect(() => {
    if (!isOpen) return;
    const updatePosition = () => {
      if (!triggerRef.current) return;
      const rect = triggerRef.current.getBoundingClientRect();
      setDropdownStyle({
        position: "fixed",
        ...(placement === "top"
          ? { bottom: window.innerHeight - rect.top + 4 }
          : { top: rect.bottom + 4 }),
        left: Math.max(8, Math.min(rect.left, window.innerWidth - Math.max(rect.width, compact ? 224 : 0) - 8)),
        width: Math.max(rect.width, compact || ghost ? 224 : 0),
        zIndex: 9999,
      });
    };
    updatePosition();
    window.addEventListener("scroll", updatePosition, true);
    window.addEventListener("resize", updatePosition);
    return () => {
      window.removeEventListener("scroll", updatePosition, true);
      window.removeEventListener("resize", updatePosition);
    };
  }, [isOpen, placement, compact, ghost]);
  const dropdown = isOpen ? (
    <div
      ref={dropdownRef}
      id={listboxId}
      style={dropdownStyle}
      className={cn(
        "select-dropdown-enter lin-popover",
        "overflow-hidden"
      )}
      role="listbox"
    >
      <div
        className={cn(
          "max-h-72 overflow-y-auto py-1.5",
          "[scrollbar-width:thin]",
          "[scrollbar-color:theme(colors.surface.300)_transparent]",
          "dark:[scrollbar-color:theme(colors.surface.600)_transparent]",
          "[&::-webkit-scrollbar]:w-1.5",
          "[&::-webkit-scrollbar-track]:bg-transparent",
          "[&::-webkit-scrollbar-thumb]:rounded-full",
          "[&::-webkit-scrollbar-thumb]:bg-surface-300",
          "[&::-webkit-scrollbar-thumb:hover]:bg-surface-400",
          "dark:[&::-webkit-scrollbar-thumb]:bg-surface-600",
          "dark:[&::-webkit-scrollbar-thumb:hover]:bg-surface-500"
        )}
      >
        {options.map((option, index) => {
          const isSelected = option.value === value;
          const isActive = index === activeIndex;
          return (
            <button
              key={option.value}
              id={`${listboxId}-option-${index}`}
              type="button"
              role="option"
              tabIndex={-1}
              aria-selected={isSelected}
              data-active={isActive}
              onMouseEnter={() => setActiveIndex(index)}
              onClick={() => {
                chooseOption(index);
              }}
              className={cn(
                "lin-menu-item",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-primary-600",
                isSelected && "font-medium"
              )}
            >
              {option.icon && (
                <span className="flex shrink-0 items-center">{option.icon}</span>
              )}
              <span className="min-w-0 flex-1 truncate">{option.label}</span>
              {option.meta && (
                <span className="shrink-0 text-xs text-ink-secondary">
                  {option.meta}
                </span>
              )}
              {isSelected && (
                <Check className="h-3.5 w-3.5 shrink-0 !text-ink-primary" />
              )}
            </button>
          );
        })}
      </div>
    </div>
  ) : null;

  return (
    <div ref={wrapperRef} className={cn("relative w-full", className)}>
      {label && (
        <span id={labelId} className="mb-1.5 block text-xs font-medium text-ink-label">
          {label}
        </span>
      )}

      <div className="relative">
        <button
          ref={triggerRef}
          type="button"
          disabled={disabled}
          className={cn(
            "flex w-full items-center gap-2 text-left text-[13px] font-normal",
            "transition-[background-color,border-color,box-shadow] duration-150",
            "focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-600/60",
            ghost
              ? cn("sidebar-navigation-link", compact && "w-7 justify-center px-0")
              : cn(
                  compact ? "h-[30px] justify-center px-0" : "h-[30px] pl-2.5 pr-2",
                  "lin-select rounded-lg",
                  isOpen && "lin-select-open",
                  error && "!border-red-500"
                ),
            disabled && "opacity-50 cursor-not-allowed"
          )}
          role="combobox"
          aria-label={ariaLabel}
          aria-labelledby={ariaLabel ? undefined : label ? `${labelId} ${valueId}` : valueId}
          aria-controls={listboxId}
          aria-haspopup="listbox"
          aria-expanded={isOpen}
          aria-activedescendant={isOpen && options.length ? `${listboxId}-option-${activeIndex}` : undefined}
          aria-invalid={Boolean(error)}
          aria-describedby={error ? errorId : hint ? hintId : undefined}
          onKeyDown={handleTriggerKeyDown}
          onClick={() => {
            if (!isOpen) setActiveIndex(selectedIndex >= 0 ? selectedIndex : 0);
            setIsOpen((open) => !open);
          }}
        >
          {selected?.icon && (
            <span className="flex shrink-0 items-center">{selected.icon}</span>
          )}
          <span
            id={valueId}
            className={cn(
              compact ? "sr-only" : "min-w-0 flex-1 truncate",
              ghost
                ? "text-inherit"
                : selected
                  ? "text-ink-primary"
                  : "text-ink-disabled"
            )}
          >
            {selected?.label || placeholder || "Selecione..."}
          </span>
          {selected?.meta && (
            <span className="shrink-0 text-xs text-ink-secondary">
              {selected.meta}
            </span>
          )}
          <ChevronDown
            className={cn(
              compact ? "hidden" : "h-3.5 w-3.5 shrink-0 text-ink-secondary",
              "transition-transform duration-150",
              isOpen && "rotate-180"
            )}
          />
        </button>
      </div>

      {hint && !error && (
        <p id={hintId} className="mt-1.5 text-xs text-ink-secondary">
          {hint}
        </p>
      )}
      {error && (
        <p id={errorId} role="alert" className="mt-1.5 text-xs text-red-600 dark:text-red-400">
          {error}
        </p>
      )}

      {typeof document !== "undefined" && createPortal(dropdown, document.body)}
    </div>
  );
}

export default Select;
