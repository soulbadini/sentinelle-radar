-- Initialisation PostgreSQL de Sentinelle Radar (exécutée au premier démarrage uniquement).
-- Le schéma complet (sessions, pages explorées, tables d'indicateurs pour Superset)
-- est livré par Doua dans radar/stockage/. Ce fichier crée seulement une table de contrôle,
-- pour vérifier que la base démarre.

CREATE TABLE IF NOT EXISTS version_schema (
    version      integer     PRIMARY KEY,
    description  text        NOT NULL,
    appliquee_le timestamptz NOT NULL DEFAULT now()
);

INSERT INTO version_schema (version, description) VALUES (0, 'Initialisation de la plateforme')
ON CONFLICT DO NOTHING;
