-- The users of the development stack (the `db-users` service in docker-compose.yml). A user that exists already is
-- left as it is, so this can run on every `up`.
--
-- The rows are what the Kotlin user CLI (`userCLI add-user`) wrote, so Kotlin's password login still works with them:
-- the password of test.user@example.com and naomi-support@imperial.ac.uk is "password" (bcrypt). The guest user's
-- password is a random one, as the CLI makes for a user with no password: nobody logs in as the guest.
--
-- The Python API needs only `id` and `username`. It adds any other user on their first login.
--
-- - test.user@example.com: the user to log in as
-- - naomi-support@imperial.ac.uk: an error report copies the project to this user, who must exist
-- - guest: Kotlin's user for anyone who has not logged in

INSERT INTO users (id, username, password, serializedprofile)
VALUES
    ('test.user@example.com', 'test.user@example.com',
     '$2a$10$pU0qhrztkWfiqO0PqKJw7u.Y8d5N7nigJmCp5I/ICvdPASSUJc2hC',
     '{"id":"test.user@example.com","attributes":{"username":"test.user@example.com"},"authenticationAttributes":{},"isRemembered":false,"roles":[],"permissions":[],"clientName":null,"linkedId":null,"canAttributesBeMerged":true}'),
    ('naomi-support@imperial.ac.uk', 'naomi-support@imperial.ac.uk',
     '$2a$10$qF/MG8SXqorvyzw5lBiIQ.sZQ.Ozofz3kYUdfLUXq8LyYGlxQDVF.',
     '{"id":"naomi-support@imperial.ac.uk","attributes":{"username":"naomi-support@imperial.ac.uk"},"authenticationAttributes":{},"isRemembered":false,"roles":[],"permissions":[],"clientName":null,"linkedId":null,"canAttributesBeMerged":true}'),
    ('guest', 'guest',
     '$2a$10$971NO7WAeGIIrzQHFUvFBOBFpQ/pNsl6AariH21oy/dN1gO6NUzyK',
     '{"id":"guest","attributes":{"username":"guest"},"authenticationAttributes":{},"isRemembered":false,"roles":[],"permissions":[],"clientName":null,"linkedId":null,"canAttributesBeMerged":true}')
ON CONFLICT (id) DO NOTHING;
