// The run record page is TemplatePage for every run template, `ml-rl` included (contract
// 13.2 step 3): sections, the W&B / TensorBoard panels and the edit form all come from the
// template and the components under `runs/components/`. TemplatePage `extends RunsPage`.
// `RunRecordPage` stays as the name older imports use.
export { TemplatePage as RunRecordPage } from "/research/runs/template-page.js";
