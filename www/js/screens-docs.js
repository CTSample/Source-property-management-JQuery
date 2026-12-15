/* screens-docs.js - documents panel (upload/download), correspondence, tasks and diary. */
(function ($) {
    // read a File into base64 using the FileReader API (IE10+ / era-appropriate polyfill not needed for the test browser)
    function readFile(file, cb) {
        var r = new FileReader();
        r.onload = function () { cb(String(r.result).split(',')[1] || ''); };
        r.readAsDataURL(file);
    }

    // Reusable panel placed inside Customer / Policy / Claim tabs
    PI.docsPanel = function ($p, entity, entityId, customerId, policyId) {
        var $tools = $('<div class="toolbar"></div>').appendTo($p), $docs = $('<div></div>').appendTo($p), $mail = $('<div></div>');
        function loadDocs() {
            PI.api.run('docs.list', { entity: entity, entity_id: entityId }, function (rows) {
                PI.grid($docs, { columns: [{ key: 'title', label: 'Title' }, { key: 'filename', label: 'File' }, { key: 'size', label: 'Bytes', int: true }, { key: 'ts', label: 'Uploaded' }, { key: 'username', label: 'By' },
                    { key: 'doc_id', label: '', render: function (r) { return '<button type="button" class="dl" data-id="' + PI.esc(r.doc_id) + '">Download</button>' + (PI.can('doc.delete') ? ' <button type="button" class="rm" data-id="' + PI.esc(r.doc_id) + '">Delete</button>' : ''); } }],
                    rows: rows, empty: 'No documents.', sortable: false,
                    afterDraw: function ($h) {
                        $h.find('button').button();
                        $h.find('.dl').click(function () {
                            PI.api.run('docs.download', { doc_id: $(this).attr('data-id') }, function (d) { PI.download(d.filename, d.content_b64, 'application/octet-stream', true); });
                        });
                        $h.find('.rm').click(function () {
                            var id = $(this).attr('data-id');
                            PI.confirm('Delete document', 'Delete this document permanently?', function () { PI.api.run('docs.delete', { doc_id: id }, function () { PI.say('ok', 'Document deleted.'); loadDocs(); }); }, 'Delete');
                        });
                    } });
            });
        }
        if (PI.can('doc.upload')) {
            $tools.append($('<button type="button">Upload document</button>').button().click(function () {
                var $f = PI.buildForm([{ name: 'title', label: 'Title', required: true, max: 120 }]);
                $f.append('<label for="upFile">File *</label><input type="file" id="upFile" name="file"><div class="err" data-for="file"></div>');
                var $d = PI.dialog({ title: 'Upload document', width: 440, content: $f, buttons: {
                    'Upload': function () {
                        var d = PI.validateForm($f), file = $f.find('#upFile')[0].files[0];
                        if (!file) { $f.find('.err[data-for="file"]').text('Choose a file'); return; }
                        if (!d) { return; }
                        readFile(file, function (b64) {
                            PI.api.call('docs.upload', { entity: entity, entity_id: entityId, title: d.title, filename: file.name, content_b64: b64 })
                                .done(function () { $d.dialog('close'); PI.say('ok', 'Document uploaded.'); loadDocs(); }).fail(function (e) { PI.formError($f, e); });
                        });
                    }, 'Cancel': function () { $(this).dialog('close'); } } });
            }));
        }
        if (PI.can('doc.generate') && customerId) {
            $tools.append($('<button type="button">Generate letter</button>').button().click(function () {
                PI.api.run('templates.list', {}, function (tpls) {
                    var opts = $.map($.grep(tpls, function (t) { return t.active; }), function (t) { return { value: t.code, label: t.code }; });
                    PI.formDialog({ title: 'Generate letter', width: 440, fields: [{ name: 'template', label: 'Template', type: 'select', options: opts, required: true, blank: '' }], saveLabel: 'Generate',
                        onSave: function (d) { d.customer_id = customerId; if (policyId || entity === 'POLICY') { d.policy_id = policyId || entityId; } return PI.api.call('correspondence.generate', d); },
                        done: function (r) { PI.say('ok', 'Letter generated.'); PI.dialog({ title: r.subject, width: 560, content: $('<pre style="white-space:pre-wrap"></pre>').text(r.body), buttons: { 'Close': function () { $(this).dialog('close'); } } }); loadMail(); } });
                });
            }));
        }
        $p.append('<h3>Correspondence</h3>').append($mail);
        function loadMail() {
            if (!customerId) { return; }
            PI.api.run('correspondence.list', { customer_id: customerId }, function (rows) {
                PI.grid($mail, { columns: [{ key: 'ts', label: 'Generated' }, { key: 'template_code', label: 'Template' }, { key: 'subject', label: 'Subject' }, { key: 'username', label: 'By' }], rows: rows, empty: 'No letters generated.', sortable: false,
                    onRow: function (r) { PI.dialog({ title: r.subject, width: 560, content: $('<pre style="white-space:pre-wrap"></pre>').text(r.body), buttons: { 'Close': function () { $(this).dialog('close'); } } }); } });
            });
        }
        loadDocs();
        loadMail();
    };

    PI.screens.tasks = {
        title: 'Tasks & diary', group: 'Workflow', perm: 'task.view',
        render: function ($el) {
            var $res = $('<div></div>'), scope = 'mine';
            $el.append($('<div class="toolbar"></div>').append($('<button type="button">New task</button>').button().click(function () {
                PI.formDialog({ title: 'New task', width: 440, fields: [
                    { name: 'kind', label: 'Type', type: 'select', options: ['TASK', 'DIARY'], value: 'TASK', half: true, blank: '' }, { name: 'due_date', label: 'Due date', type: 'date', required: true, half: true, value: PI.addDays(PI.today(), 3) },
                    { name: 'title', label: 'Title', required: true, max: 150 }, { name: 'notes', label: 'Notes', type: 'textarea', max: 1000 }],
                    onSave: function (d) { return PI.api.call('tasks.save', d); }, done: function () { PI.say('ok', 'Task created.'); load(); } });
            })));
            if (PI.can('task.all')) {
                $el.find('.toolbar').append($('<select id="taskScope"><option value="mine">My tasks</option><option value="all">Everyone</option></select>').change(function () { scope = $(this).val(); load(); }));
            }
            $el.append($res);
            function load() {
                PI.api.run('tasks.list', { scope: scope, status: 'OPEN' }, function (rows) {
                    PI.grid($res, { columns: [{ key: 'due_date', label: 'Due' }, { key: 'kind', label: 'Type' }, { key: 'title', label: 'Title' }, { key: 'assignee', label: 'Assigned to' }, { key: 'overdue', label: 'Overdue', bool: true },
                        { key: 'task_id', label: '', render: function (r) { return '<button type="button" class="done" data-id="' + PI.esc(r.task_id) + '">Complete</button>'; } }],
                        rows: rows, empty: 'No open tasks.', afterDraw: function ($h) {
                            $h.find('button').button().click(function () { PI.api.run('tasks.complete', { task_id: $(this).attr('data-id') }, function () { PI.say('ok', 'Task completed.'); load(); }); });
                        } });
                });
            }
            load();
        }
    };

    PI.screens.templates = {
        title: 'Letter templates', group: 'Workflow', perm: 'doc.view',
        render: function ($el) {
            var $res = $('<div></div>');
            if (PI.can('doc.template')) { $el.append($('<div class="toolbar"></div>').append($('<button type="button">New template</button>').button().click(function () { edit(null); }))); }
            $el.append($res);
            function edit(t) {
                t = t || {};
                PI.formDialog({ title: 'Template', width: 560, fields: [{ name: 'code', label: 'Code', required: true, max: 30, value: t.code, half: true }, { name: 'active', label: 'Active', type: 'checkbox', value: t.code ? t.active : 1 },
                    { name: 'name', label: 'Subject (merge fields allowed)', required: true, max: 100, value: t.name },
                    { name: 'body', label: 'Body', type: 'textarea', required: true, max: 5000, value: t.body, hint: 'Merge fields: {{first_name}} {{last_name}} {{policy_no}} {{effective}} {{expiration}} {{premium}} {{today}}' }],
                    onSave: function (d) { return PI.api.call('templates.save', d); }, done: function () { PI.say('ok', 'Template saved.'); PI.app.open('templates'); } });
            }
            PI.api.run('templates.list', {}, function (rows) {
                PI.grid($res, { columns: [{ key: 'code', label: 'Code' }, { key: 'name', label: 'Subject' }, { key: 'active', label: 'Active', bool: true }], rows: rows, onRow: PI.can('doc.template') ? edit : null });
            });
        }
    };

    PI.screens.batch = {
        title: 'Batch jobs', group: 'Workflow', perm: 'batch.view',
        render: function ($el) {
            var $res = $('<div></div>'), $hist = $('<div></div>');
            $el.append($res).append('<h3>Run history</h3>').append($hist);
            function load() {
                PI.api.run('batch.list', {}, function (rows) {
                    PI.grid($res, { columns: [{ key: 'job', label: 'Job' }, { key: 'title', label: 'Description' }, { key: 'last', label: 'Last status', render: function (r) { return r.last ? PI.pill(r.last.status) : 'never run'; } },
                        { key: 'last2', label: 'Last result', render: function (r) { return r.last ? PI.esc(r.last.message) : ''; } },
                        { key: 'run', label: '', render: function (r) { return PI.can('batch.run') ? '<button type="button" class="runjob" data-job="' + PI.esc(r.job) + '">Run now</button>' : ''; } }],
                        rows: rows, sortable: false, footer: false, afterDraw: function ($h) {
                            $h.find('button').button().click(function () {
                                var j = $(this).attr('data-job');
                                PI.api.run('batch.run', { job: j }, function (r) { PI.say(r.status === 'OK' ? 'ok' : 'error', j + ': ' + r.message); load(); });
                            });
                        } });
                });
                PI.api.run('batch.history', {}, function (rows) {
                    PI.grid($hist, { columns: [{ key: 'run_id', label: 'Run' }, { key: 'job', label: 'Job' }, { key: 'run_date', label: 'Run date' }, { key: 'started', label: 'Started' }, { key: 'status', label: 'Status', pill: true },
                        { key: 'affected', label: 'Affected', int: true }, { key: 'message', label: 'Message' }], rows: rows, empty: 'No runs yet.' });
                });
            }
            load();
        }
    };
})(jQuery);
