/* forms.js - dialog and form builders on top of jQuery UI dialog / datepicker / button. */
(function ($) {
    var seq = 0;

    // Open a modal dialog with arbitrary content.  opts: {title, width, content (html or jQuery), buttons: {label: fn}, close}
    PI.dialog = function (opts) {
        var $d = $('<div></div>').appendTo('#dialogHost');
        if (typeof opts.content === 'string') { $d.html(opts.content); } else if (opts.content) { $d.append(opts.content); }
        $d.dialog({
            title: opts.title,
            modal: true,
            width: opts.width || 520,
            maxHeight: 640,
            position: 'center',
            resizable: false,
            buttons: opts.buttons || {},
            close: function () { if (opts.close) { opts.close(); } $d.dialog('destroy').remove(); }
        });
        return $d;
    };

    PI.alert = function (title, message) {
        return PI.dialog({ title: title, width: 420, content: $('<p></p>').text(message), buttons: { 'OK': function () { $(this).dialog('close'); } } });
    };

    PI.confirm = function (title, message, onYes, yesLabel) {
        var b = {};
        b[yesLabel || 'Yes'] = function () { var $d = $(this); $d.dialog('close'); onYes(); };
        b['Cancel'] = function () { $(this).dialog('close'); };
        return PI.dialog({ title: title, width: 440, content: $('<p></p>').text(message), buttons: b });
    };

    // Build form markup from field specs: {name,label,type,options,required,max,min,half,value,hint}
    PI.buildForm = function (fields) {
        var $f = $('<form class="f" autocomplete="off" novalidate="novalidate"></form>'), $row = null, id = ++seq;
        $.each(fields, function (i, f) {
            var fid = 'f' + id + '_' + f.name, $w = $('<div></div>'), $in;
            if (f.type === 'checkbox') {
                $w.addClass('check');
                $in = $('<input type="checkbox" />').attr({ name: f.name, id: fid });
                $w.append($in).append($('<label></label>').attr('for', fid).text(' ' + f.label));
            } else {
                $w.append($('<label></label>').attr('for', fid).text(f.label + (f.required ? ' *' : '')));
                if (f.type === 'select') {
                    $in = $('<select></select>').attr({ name: f.name, id: fid }).html(PI.options(f.options || [], f.value, f.blank === undefined ? '' : f.blank));
                } else if (f.type === 'textarea') {
                    $in = $('<textarea rows="3"></textarea>').attr({ name: f.name, id: fid });
                } else {
                    $in = $('<input />').attr({ type: f.type === 'password' ? 'password' : 'text', name: f.name, id: fid });
                    if (f.max) { $in.attr('maxlength', f.max); }
                }
                $w.append($in);
            }
            if (f.value !== undefined && f.type !== 'select') { f.type === 'checkbox' ? $in.prop('checked', !!f.value) : $in.val(f.value); }
            if (f.type === 'date') { $in.datepicker({ dateFormat: 'yy-mm-dd', changeMonth: true, changeYear: true, yearRange: 'c-100:c+5' }); }
            if (f.hint) { $w.append($('<div class="mono"></div>').css('color', '#777').text(f.hint)); }
            $w.append($('<div class="err"></div>').attr('data-for', f.name));
            if (f.half) {
                $w.addClass('col');
                if (!$row) { $row = $('<div class="row"></div>').appendTo($f); }
                $row.append($w);
                if ($row.children().length === 2) { $row = null; }
            } else {
                $row = null;
                $f.append($w);
            }
        });
        $f.data('fields', fields);
        return $f;
    };

    // Client-side checks that mirror the server rules; the server remains the authority.
    PI.validateForm = function ($f) {
        var ok = true, data = PI.formData($f);
        $f.find('.err').text('');
        $f.find('.invalid').removeClass('invalid');
        $.each($f.data('fields'), function (i, f) {
            var v = data[f.name], msg = '';
            if (f.type === 'checkbox') { return; }
            if (f.required && (v === undefined || v === '')) { msg = f.label + ' is required'; }
            else if (v !== '' && v !== undefined) {
                if (f.type === 'date' && !PI.isIsoDate(v)) { msg = 'Use the format YYYY-MM-DD'; }
                else if (f.type === 'int' && !/^-?\d+$/.test(v)) { msg = 'Enter a whole number'; }
                else if (f.type === 'money' && !/^\d+(\.\d{1,2})?$/.test(v)) { msg = 'Enter an amount such as 1250.00'; }
                else if (f.type === 'email' && !/^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$/.test(v)) { msg = 'Enter a valid email address'; }
                else if (f.min !== undefined && Number(v) < f.min) { msg = 'Must be at least ' + f.min; }
                else if (f.maxValue !== undefined && Number(v) > f.maxValue) { msg = 'Must be at most ' + f.maxValue; }
            }
            if (msg) {
                ok = false;
                $f.find('.err[data-for="' + f.name + '"]').text(msg);
                $f.find('[name="' + f.name + '"]').addClass('invalid');
            }
        });
        return ok ? data : null;
    };

    // Show an API error under the form
    PI.formError = function ($f, e) {
        $f.find('.formerr').remove();
        $('<div class="banner error formerr" role="alert"></div>').text(e.message).prependTo($f);
    };

    // One-call modal form.  opts: {title, fields, width, saveLabel, onSave(data) -> promise}
    PI.formDialog = function (opts) {
        var $f = PI.buildForm(opts.fields), $d;
        function submit() {
            var data = PI.validateForm($f);
            if (!data) { return; }
            $f.find('.formerr').remove();
            opts.onSave(data).done(function (res) { $d.dialog('close'); if (opts.done) { opts.done(res, data); } })
              .fail(function (e) { PI.formError($f, e); });
        }
        var b = {};
        b[opts.saveLabel || 'Save'] = submit;
        b['Cancel'] = function () { $(this).dialog('close'); };
        $d = PI.dialog({ title: opts.title, width: opts.width || 520, content: $f, buttons: b });
        $f.submit(function (ev) { ev.preventDefault(); submit(); });
        return $d;
    };

    // Search form bar: fields [{name,label,type,options}], onSearch(params)
    PI.searchBar = function (fields, onSearch, initial) {
        var $box = $('<form class="search-form"></form>');
        $.each(fields, function (i, f) {
            var fid = 'sb_' + f.name + (++seq);
            $box.append($('<label></label>').attr('for', fid).text(f.label + ':'));
            if (f.type === 'select') {
                $box.append($('<select></select>').attr({ name: f.name, id: fid }).html(PI.options(f.options, (initial || {})[f.name], 'Any')));
            } else {
                var $i = $('<input type="text" />').attr({ name: f.name, id: fid, size: f.size || 14 }).val((initial || {})[f.name] || '');
                if (f.type === 'date') { $i.datepicker({ dateFormat: 'yy-mm-dd', changeMonth: true, changeYear: true }); }
                $box.append($i);
            }
        });
        $box.append($('<button type="submit">Search</button>').button());
        $box.append($('<button type="button">Clear</button>').button().click(function () { $box[0].reset(); $box.find('input,select').val(''); onSearch({}); }));
        $box.submit(function (ev) {
            ev.preventDefault();
            var p = {};
            $.each(PI.formData($box), function (k, v) { if (v !== '') { p[k] = v; } });
            onSearch(p);
        });
        return $box;
    };

    // Definition-list "detail" block: PI.detail([[label, htmlOrText, isHtml]])
    PI.detail = function (pairs) {
        var $dl = $('<dl></dl>');
        $.each(pairs, function (i, p) {
            $dl.append($('<dt></dt>').text(p[0]));
            var $dd = $('<dd></dd>');
            if (p[2]) { $dd.html(p[1]); } else { $dd.text(p[1] === null || p[1] === undefined ? '' : p[1]); }
            $dl.append($dd);
        });
        return $('<div class="detail"></div>').append($dl);
    };

    // Customer / agent autocomplete bound to a hidden id field.  opts: {$input, $hidden, source: function(term, cb)}
    PI.autocomplete = function ($input, $hidden, call, labelFn) {
        $input.autocomplete({
            minLength: 2,
            delay: 250,
            source: function (req, resp) {
                call(req.term).done(function (rows) {
                    resp($.map(rows, function (r) { return { label: labelFn(r), value: labelFn(r), id: r }; }));
                }).fail(function () { resp([]); });
            },
            select: function (ev, ui) { $hidden.val(ui.item.id.customer_id || ui.item.id.agent_id || ui.item.id.policy_id); },
            change: function (ev, ui) { if (!ui.item) { $hidden.val(''); } }
        });
    };
})(jQuery);
