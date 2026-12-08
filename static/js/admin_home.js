(function () {
    "use strict";

    window.toggleElement = function (contentId, chevronId) {
        const content = document.getElementById(contentId);
        const chevron = chevronId ? document.getElementById(chevronId) : null;
        if (!content) {
            return;
        }
        content.classList.toggle("hidden");
        if (chevron) {
            chevron.classList.toggle("rotate-180");
        }
    };
})();
