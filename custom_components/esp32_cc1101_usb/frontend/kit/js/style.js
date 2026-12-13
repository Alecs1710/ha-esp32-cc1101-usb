// ha-panel-kit: styles for what the kit draws (the floating button and dialogs). Put it in the panel's shadow root
// before the panel's own styles. Colours come from the theme; --c-surface, if the panel defines it, is used first.
export const KIT_STYLE = `
.fab{display:inline-flex;align-items:center;gap:12px;height:56px;padding:0 20px 0 16px;border:none;border-radius:16px;background:var(--primary-color);color:var(--text-primary-color,#fff);font:inherit;font-size:14px;font-weight:500;letter-spacing:.1px;cursor:pointer;box-shadow:0 3px 5px -1px rgba(0,0,0,.2),0 6px 10px rgba(0,0,0,.14)}
.fab:hover{filter:brightness(1.08)}
.modal{position:fixed;inset:0;z-index:10;background:rgba(0,0,0,.5);display:flex;align-items:center;justify-content:center;padding:16px}
.modal .box{background:var(--ha-dialog-surface-background,var(--mdc-theme-surface,var(--c-surface,var(--card-background-color,#fff))));color:var(--primary-text-color);border-radius:var(--ha-dialog-border-radius,24px);width:min(760px,100%);max-height:90vh;overflow:auto;padding:24px;box-shadow:0 8px 32px rgba(0,0,0,.35)}
.modal .top{display:flex;align-items:center;gap:8px;margin-bottom:8px}
.modal h2{margin:0;flex:1;font-size:var(--ha-font-size-2xl,24px);font-weight:var(--ha-font-weight-normal,400)}
.modal .buttons{display:flex;justify-content:flex-end;gap:8px;margin-top:16px}
`;
