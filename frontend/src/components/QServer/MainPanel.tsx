import Widget from './Widget';
import { Children, isValidElement, useId } from 'react';

type MainPanelProps = {
    minimizeAllWidgets?: boolean;
    expandPanel: (bool: boolean) => void;
    tabs?: { active: number; select: (index: number) => void; labels?: readonly string[]; hidden?: readonly string[] };
    children: React.ReactNode;
};
export default function MainPanel({
    minimizeAllWidgets = false,
    expandPanel = () => {},
    tabs,
    children,
}: MainPanelProps) {
    const id = useId();
    if (tabs) {
        const panels = Children.toArray(children).filter(isValidElement<{ title: string }>);
        const shown = panels
            .map((_, i) => i)
            .filter((i) => !tabs.hidden?.includes(tabs.labels?.[i] ?? ''));
        return (
            <div className="queue-tabs">
                <div role="tablist" aria-label="QueueServer panels" hidden={shown.length < 2}>
                    {panels.map((panel, i) => shown.includes(i) && (
                        <button key={i} id={`${id}-tab-${i}`} role="tab"
                            aria-controls={`${id}-panel-${i}`} aria-selected={tabs.active === i}
                            tabIndex={tabs.active === i ? 0 : -1} onClick={() => tabs.select(i)}
                            onKeyDown={(event) => {
                                let next: number;
                                const at = shown.indexOf(i);
                                switch (event.key) {
                                    case 'ArrowRight': next = shown[(at + 1) % shown.length]; break;
                                    case 'ArrowLeft': next = shown[(at + shown.length - 1) % shown.length]; break;
                                    case 'Home': next = shown[0]; break;
                                    case 'End': next = shown[shown.length - 1]; break;
                                    default: return;
                                }
                                event.preventDefault();
                                tabs.select(next);
                                document.getElementById(`${id}-tab-${next}`)?.focus();
                            }}>
                            {tabs.labels?.[i] ?? panel.props.title}
                        </button>
                    ))}
                </div>
                {panels.map((panel, i) => (
                    <section key={i} id={`${id}-panel-${i}`} role="tabpanel"
                        aria-labelledby={`${id}-tab-${i}`} hidden={tabs.active !== i}>
                        {panel}
                    </section>
                ))}
            </div>
        );
    }
    return (
        <div className="w-full h-full px-4 py-4 flex flex-col space-y-3 overflow-auto">
            {Children.map(children, (child, index) => {
                if (isValidElement(child)) {
                    const childProps = child.props;

                    return (
                        <Widget
                            key={index}
                            title={childProps.title}
                            icon={childProps.icon}
                            expandedHeight={childProps.expandedHeight}
                            defaultHeight={childProps.defaultHeight}
                            maxHeight={childProps.maxHeight}
                            minimizeAllWidgets={minimizeAllWidgets}
                            expandPanel={expandPanel}
                        >
                            {child}
                        </Widget>
                    );
                }
            })}
        </div>
    );
}
