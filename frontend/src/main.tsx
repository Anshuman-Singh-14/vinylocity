import { createRoot } from 'react-dom/client'
import { App } from './App.tsx'
import { Provider } from './store.tsx'
import './frostpane.css'
import './app.css'

createRoot(document.getElementById('root')!).render(
  <Provider>
    <App />
  </Provider>,
)
