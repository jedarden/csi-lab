// Visual feedback toolbar. The import map in index.html resolves React.
import React from 'react';
import { createRoot } from 'react-dom/client';
import { Agentation } from 'https://esm.sh/agentation@3.1.2?external=react,react-dom';

const root = document.createElement('div');
root.id = 'agentation-root';
document.body.appendChild(root);
createRoot(root).render(React.createElement(Agentation));
