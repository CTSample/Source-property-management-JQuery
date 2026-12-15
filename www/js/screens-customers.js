/* screens-customers.js - customer search, customer 360 view, property editor. */
(function ($) {
    var STATES = ['TX', 'FL', 'CO', 'OH', 'NC', 'GA', 'CA', 'IL', 'NY', 'NE', 'AZ', 'WA', 'PA', 'MI', 'VA'];

    function customerFields(c) {
        c = c || {};
        return [
            { name: 'first_name', label: 'First name', required: true, max: 50, half: true, value: c.first_name },
            { name: 'last_name', label: 'Last name', required: true, max: 50, half: true, value: c.last_name },
            { name: 'dob', label: 'Date of birth', type: 'date', required: true, half: true, value: c.dob, hint: 'YYYY-MM-DD' },
            { name: 'phone', label: 'Phone', max: 20, half: true, value: c.phone },
            { name: 'email', label: 'Email', type: 'email', max: 120, value: c.email },
            { name: 'address', label: 'Mailing address', required: true, max: 120, value: c.address },
            { name: 'city', label: 'City', required: true, max: 60, half: true, value: c.city },
            { name: 'state', label: 'State', type: 'select', options: STATES, required: true, half: true, value: c.state, blank: '' },
            { name: 'zip', label: 'ZIP', required: true, max: 10, half: true, value: c.zip }
        ];
    }

    PI.customerDialog = function (c, done) {
        var $d = PI.formDialog({
            title: c ? 'Edit customer ' + c.customer_no : 'New customer',
            fields: customerFields(c),
            onSave: function (data) {
                if (c) { data.customer_id = c.customer_id; }
                return PI.api.call('customers.save', data).then(null, function (e) {
                    if (e.code === 'DUPLICATE') {
                        var dfd = $.Deferred();
                        PI.confirm('Possible duplicate', e.message, function () {
                            data.force = true;
                            PI.api.call('customers.save', data).done(function (r) { $d.dialog('close'); PI.say('ok', 'Customer saved.'); if (done) { done(r); } dfd.resolve(r); })
                                .fail(function (e2) { dfd.reject(e2); });
                        }, 'Save anyway');
                        return dfd.promise();   // stays pending until the user decides
                    }
                    return $.Deferred().reject(e).promise();
                });
            },
            done: function (r) { PI.say('ok', 'Customer saved.'); if (done) { done(r); } }
        });
        return $d;
    };

    PI.propertyDialog = function (customerId, p, done) {
        p = p || {};
        PI.formDialog({
            title: p.property_id ? 'Edit property' : 'New property',
            fields: [
                { name: 'address', label: 'Property address', required: true, max: 120, value: p.address },
                { name: 'city', label: 'City', required: true, max: 60, half: true, value: p.city },
                { name: 'state', label: 'State', type: 'select', options: STATES, required: true, half: true, value: p.state, blank: '' },
                { name: 'zip', label: 'ZIP', required: true, max: 10, half: true, value: p.zip },
                { name: 'year_built', label: 'Year built', type: 'int', required: true, half: true, value: p.year_built, min: 1800 },
                { name: 'construction', label: 'Construction', type: 'select', options: PI.lookup('CONSTRUCTION').length ? $.map(PI.lookup('CONSTRUCTION'), function (x) { return { value: x.code, label: x.label }; }) : ['FRAME', 'MASONRY', 'BRICK_VENEER', 'STEEL', 'SUPERIOR'], required: true, half: true, value: p.construction, blank: '' },
                { name: 'roof_type', label: 'Roof type', type: 'select', options: ['ASPHALT', 'TILE', 'METAL', 'WOOD_SHAKE', 'FLAT'], required: true, half: true, value: p.roof_type, blank: '' },
                { name: 'sq_ft', label: 'Square feet', type: 'int', required: true, half: true, value: p.sq_ft, min: 200 },
                { name: 'stories', label: 'Stories', type: 'int', half: true, value: p.stories || 1, min: 1 },
                { name: 'protection_class', label: 'Protection class (1-10)', type: 'int', required: true, half: true, value: p.protection_class, min: 1, maxValue: 10 },
                { name: 'dwelling_value', label: 'Replacement cost ($)', type: 'int', required: true, half: true, value: p.dwelling_value, min: 20000 },
                { name: 'prior_claims', label: 'Prior claims', type: 'int', half: true, value: p.prior_claims || 0, min: 0 },
                { name: 'has_alarm', label: 'Monitored alarm installed', type: 'checkbox', value: p.has_alarm }
            ],
            onSave: function (d) { d.customer_id = customerId; if (p.property_id) { d.property_id = p.property_id; } return PI.api.call('properties.save', d); },
            done: function () { PI.say('ok', 'Property saved.'); if (done) { done(); } }
        });
    };

    function showCustomer(id) {
        var $host = $('#screen').empty().append('<h2>Customer</h2>');
        var $tools = $('<div class="toolbar"></div>').appendTo($host), $body = $('<div></div>').appendTo($host);
        $tools.append($('<button type="button">Back to search</button>').button().click(function () { PI.app.open('customers'); }));
        PI.api.run('customers.get', { customer_id: id }, function (c) {
            $host.find('h2').text(c.first_name + ' ' + c.last_name + '  -  ' + c.customer_no);
            if (PI.can('customer.edit')) {
                $tools.append($('<button type="button">Edit customer</button>').button().click(function () { PI.customerDialog(c, function () { showCustomer(id); }); }));
                $tools.append($('<button type="button">Add property</button>').button().click(function () { PI.propertyDialog(id, null, function () { showCustomer(id); }); }));
            }
            if (PI.can('policy.quote') && c.properties.length) {
                $tools.append($('<button type="button">New quote</button>').button().click(function () { PI.quoteDialog(c, null); }));
            }
            PI.tabs($body, [
                { id: 'summary', title: 'Summary', render: function ($p) {
                    $p.append(PI.detail([['Customer no.', c.customer_no], ['Date of birth', c.dob], ['Email', c.email], ['Phone', c.phone],
                        ['Address', c.address + ', ' + c.city + ', ' + c.state + ' ' + c.zip], ['Status', PI.pill(c.status), true]]));
                    $p.append('<h3>History</h3>');
                    var $h = $('<div></div>').appendTo($p);
                    PI.grid($h, { columns: [{ key: 'ts', label: 'When' }, { key: 'username', label: 'User' }, { key: 'action', label: 'Action' }, { key: 'detail', label: 'Detail' }], rows: c.history, sortable: false });
                } },
                { id: 'props', title: 'Properties (' + c.properties.length + ')', render: function ($p) {
                    PI.grid($p, { columns: [{ key: 'address', label: 'Address' }, { key: 'city', label: 'City' }, { key: 'state', label: 'State' }, { key: 'year_built', label: 'Built' },
                        { key: 'construction', label: 'Construction' }, { key: 'roof_type', label: 'Roof' }, { key: 'protection_class', label: 'Prot. class', num: true },
                        { key: 'dwelling_value', label: 'Replacement cost', money: true }], rows: c.properties, empty: 'No properties on file.',
                        onRow: function (r) { if (PI.can('customer.edit')) { PI.propertyDialog(id, r, function () { showCustomer(id); }); } } });
                } },
                { id: 'pol', title: 'Policies (' + c.policies.length + ')', render: function ($p) {
                    PI.grid($p, { columns: [{ key: 'policy_no', label: 'Policy' }, { key: 'status', label: 'Status', pill: true }, { key: 'effective', label: 'Effective' },
                        { key: 'expiration', label: 'Expires' }, { key: 'premium', label: 'Premium', money: true }], rows: c.policies, empty: 'No policies.',
                        onRow: function (r) { PI.app.open('policy', { id: r.policy_id }); } });
                } },
                { id: 'clm', title: 'Claims (' + c.claims.length + ')', render: function ($p) {
                    PI.grid($p, { columns: [{ key: 'claim_no', label: 'Claim' }, { key: 'status', label: 'Status', pill: true }, { key: 'loss_date', label: 'Loss date' }, { key: 'cause', label: 'Cause' }],
                        rows: c.claims, empty: 'No claims.', onRow: function (r) { PI.app.open('claim', { id: r.claim_id }); } });
                } },
                { id: 'docs', title: 'Documents & letters', render: function ($p) { PI.docsPanel($p, 'CUSTOMER', id, id); } }
            ]);
        });
    }

    PI.screens.customers = {
        title: 'Customers', group: 'Policy Admin', perm: 'customer.view',
        render: function ($el, args) {
            var $tools = $('<div class="toolbar"></div>').appendTo($el), $res = $('<div></div>');
            if (PI.can('customer.edit')) {
                $tools.append($('<button type="button">New customer</button>').button({ icons: { primary: 'ui-icon-plus' } }).click(function () {
                    PI.customerDialog(null, function (r) { showCustomer(r.customer_id); });
                }));
            }
            function search(p) {
                PI.api.run('customers.search', p, function (rows) {
                    PI.grid($res, { columns: [{ key: 'customer_no', label: 'Customer no.' }, { key: 'last_name', label: 'Last name' }, { key: 'first_name', label: 'First name' },
                        { key: 'email', label: 'Email' }, { key: 'city', label: 'City' }, { key: 'state', label: 'State' }, { key: 'active_policies', label: 'Active policies', num: true }],
                        rows: rows, onRow: function (r) { showCustomer(r.customer_id); }, limitNote: 200, empty: 'No customers match your search.' });
                });
            }
            $el.append(PI.searchBar([{ name: 'last_name', label: 'Last name' }, { name: 'first_name', label: 'First name' }, { name: 'customer_no', label: 'Customer no.' }, { name: 'city', label: 'City' }], search));
            $el.append($res);
            search({});
        }
    };

    PI.screens.customer = { title: 'Customer', group: 'Policy Admin', perm: 'customer.view', hidden: true, render: function ($el, a) { showCustomer(a.id); } };
})(jQuery);
