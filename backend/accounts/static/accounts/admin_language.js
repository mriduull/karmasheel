"use strict";

/* Changing the language loads the page again. Ask first on every page with something
 * to fill in: a form that came back with errors looks unchanged but is not saved. */
{
    const form = document.getElementById("language-form");
    const editable =
        '#content form[method="post"]:not(#login-form) ' +
        ':is(input:not([type="hidden"], [type="submit"], .action-select, #action-toggle), select, textarea)';

    form.addEventListener("submit", (event) => {
        const fields = [...document.querySelectorAll(editable)].filter(
            (field) => !field.disabled && !field.closest(".actions"),
        );
        if (fields.length && !window.confirm(form.dataset.confirm)) {
            event.preventDefault();
        }
    });
}
