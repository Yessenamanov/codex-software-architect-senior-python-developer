// Chrome manifest content scripts are classic scripts. Load the compiled module from the
// extension package so the extraction implementation can stay typed and unit-testable.
void import(chrome.runtime.getURL("content_script.js"));

