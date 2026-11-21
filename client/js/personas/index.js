/**
 * F.R.E.J.A. Persona Registry & Loader
 * 
 * Aggregates all individual personality definitions into a single registry,
 * populating window.FREJA_PERSONA_PRESETS for quick lookups and seamless UI switching.
 */
(function() {
    window.FREJA_PERSONAS = window.FREJA_PERSONAS || {};

    // Load any user-created custom companion personas from LocalStorage
    try {
        const storedCustom = localStorage.getItem("freja_custom_personas");
        if (storedCustom) {
            const parsed = JSON.parse(storedCustom);
            if (typeof parsed === 'object') {
                Object.assign(window.FREJA_PERSONAS, parsed);
            }
        }
    } catch (e) {
        console.warn("[PERSONAS] Could not load custom personas:", e);
    }

    // Build the string lookup dictionary expected by existing UI components
    const presets = {};
    for (const [key, config] of Object.entries(window.FREJA_PERSONAS)) {
        presets[key] = config.prompt;
    }

    window.FREJA_PERSONA_PRESETS = presets;

    /**
     * Helper to get a persona configuration by id.
     * @param {string} id
     * @returns {object} Persona object with id, name, badge, prompt, etc.
     */
    window.getFrejaPersona = function(id) {
        return window.FREJA_PERSONAS[id] || window.FREJA_PERSONAS.tars;
    };

    /**
     * Helper to list all available personas for UI menus.
     * @returns {Array<object>}
     */
    window.getFrejaPersonaList = function() {
        return Object.values(window.FREJA_PERSONAS);
    };

    console.log(`[PERSONAS] Loaded ${Object.keys(window.FREJA_PERSONAS).length} Freja personalities:`, Object.keys(window.FREJA_PERSONAS).join(", "));
})();
