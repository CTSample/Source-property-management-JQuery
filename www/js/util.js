/* util.js - namespace, formatting and small DOM helpers.  Written in the 2011-era module style (one global, IIFE). */
var PI = window.PI || {};

(function ($) {
    PI.screens = {};     // name -> { title, perm, group, render: function ($el, args) }
    PI.state = { user: null, token: null, sessionMinutes: 20 };

    // Escape text for safe insertion into HTML.  Every dynamic value written to markup goes through this.
    PI.esc = function (s) {
        if (s === null || s === undefined) { return ''; }
        return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    };

    PI.money = function (n) {
        if (n === null || n === undefined || n === '') { return ''; }
        var neg = n < 0, s = Math.abs(Number(n)).toFixed(2), parts = s.split('.');
        parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ',');
        return (neg ? '-' : '') + '$' + parts.join('.');
    };

    PI.int = function (n) {
        if (n === null || n === undefined || n === '') { return ''; }
        return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    };

    PI.pill = function (status) {
        return status ? '<span class="pill ' + PI.esc(status) + '">' + PI.esc(status) + '</span>' : '';
    };

    PI.can = function (perm) {
        return !!(PI.state.user && $.inArray(perm, PI.state.user.perms) !== -1);
    };

    PI.today = function () {
        var d = new Date(), m = d.getMonth() + 1, day = d.getDate();
        return d.getFullYear() + '-' + (m < 10 ? '0' : '') + m + '-' + (day < 10 ? '0' : '') + day;
    };

    PI.addDays = function (iso, days) {
        var p = iso.split('-'), d = new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2]) + days);
        var m = d.getMonth() + 1, day = d.getDate();
        return d.getFullYear() + '-' + (m < 10 ? '0' : '') + m + '-' + (day < 10 ? '0' : '') + day;
    };

    PI.isIsoDate = function (s) {
        if (!/^\d{4}-\d{2}-\d{2}$/.test(s)) { return false; }
        var p = s.split('-'), d = new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2]));
        return d.getFullYear() === Number(p[0]) && d.getMonth() === Number(p[1]) - 1 && d.getDate() === Number(p[2]);
    };

    // Banner messages in the status bar; kind = error | ok | warn
    PI.say = function (kind, text) {
        var $b = $('<div class="banner"></div>').addClass(kind).text(text);
        $('#statusBar').empty().append($b);
        if (kind === 'ok') {
            window.setTimeout(function () { $b.fadeOut(400, function () { $b.remove(); }); }, 5000);
        }
    };
    PI.clearSay = function () { $('#statusBar').empty(); };

    // Convert a form's fields to a plain object (checkboxes become true/false)
    PI.formData = function ($form) {
        var o = {};
        $.each($form.serializeArray(), function (i, f) { o[f.name] = $.trim(f.value); });
        $form.find('input:checkbox').each(function () { o[this.name] = this.checked; });
        return o;
    };

    PI.fillForm = function ($form, data) {
        $.each(data || {}, function (k, v) {
            var $f = $form.find('[name="' + k + '"]');
            if (!$f.length) { return; }
            if ($f.is(':checkbox')) { $f.prop('checked', !!v && v !== '0'); } else { $f.val(v === null ? '' : v); }
        });
    };

    PI.options = function (items, selected, blank) {
        var h = blank === undefined ? '' : '<option value="">' + PI.esc(blank) + '</option>';
        $.each(items, function (i, it) {
            var v = typeof it === 'object' ? it.value : it, l = typeof it === 'object' ? it.label : it;
            h += '<option value="' + PI.esc(v) + '"' + (String(v) === String(selected) ? ' selected="selected"' : '') + '>' + PI.esc(l) + '</option>';
        });
        return h;
    };

    // Download a text blob.  Uses a data URI so no server round trip is needed (CSV comes from the API).
    PI.download = function (filename, text, mime, base64) {
        if (window.navigator && window.navigator.msSaveBlob && !base64) {
            window.navigator.msSaveBlob(new Blob([text], { type: mime }), filename);
            return;
        }
        var href = base64 ? 'data:' + mime + ';base64,' + text : 'data:' + mime + ';charset=utf-8,' + encodeURIComponent(text);
        var $a = $('<a style="display:none"></a>').attr({ href: href, download: filename }).appendTo('body');
        $a[0].click();
        $a.remove();
    };

    // Lookup lists are cached for the session
    PI.lookups = {};
    PI.lookup = function (category) {
        return PI.lookups[category] || [];
    };
})(jQuery);
