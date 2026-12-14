-- 006: Tekmotif's departments (test data). Management and IT exist for their users;
-- Management does not take tickets.

INSERT INTO departments (code, name, email, handles_tickets) VALUES
    ('ENG', 'Engineering',            'engineering@tekmotif.test', true),
    ('PRD', 'Production',             'production@tekmotif.test',  true),
    ('QUA', 'Quality',                'quality@tekmotif.test',     true),
    ('PRC', 'Procurement',            'procurement@tekmotif.test', true),
    ('FIN', 'Finance',                'finance@tekmotif.test',     true),
    ('HR',  'Human Resources',        'hr@tekmotif.test',          true),
    ('IT',  'Information Technology', 'it@tekmotif.test',          true),
    ('MGT', 'Management',             'management@tekmotif.test',  false);
