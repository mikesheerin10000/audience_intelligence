import type {
  CSSProperties,
  InputHTMLAttributes,
  MouseEvent,
  ReactNode,
} from "react";

type CheckboxFieldProps = Omit<
  InputHTMLAttributes<HTMLInputElement>,
  "children" | "className" | "style" | "type"
> & {
  children?: ReactNode;
  className?: string;
  labelClassName?: string;
  containerStyle?: CSSProperties;
  stopClickPropagation?: boolean;
};

function joinClasses(...values: Array<string | false | null | undefined>) {
  return values.filter(Boolean).join(" ");
}

function renderLabelContent(children: ReactNode, labelClassName?: string) {
  if (typeof children === "string" || typeof children === "number") {
    return (
      <span className={joinClasses("checkbox-field__label", labelClassName)}>
        {children}
      </span>
    );
  }
  return children;
}

export default function CheckboxField({
  children,
  className,
  labelClassName,
  containerStyle,
  disabled,
  stopClickPropagation = false,
  ...inputProps
}: CheckboxFieldProps) {
  const stopEvent = (event: MouseEvent<HTMLElement>) => {
    if (stopClickPropagation) event.stopPropagation();
  };

  return (
    <label
      className={joinClasses(
        "checkbox-field",
        className,
        disabled && "is-disabled",
      )}
      style={containerStyle}
      onClick={stopEvent}
      onMouseDown={stopEvent}
    >
      <input
        {...inputProps}
        type="checkbox"
        disabled={disabled}
        className="checkbox-field__input"
        onClick={stopEvent}
        onMouseDown={stopEvent}
      />
      {children != null && renderLabelContent(children, labelClassName)}
    </label>
  );
}
