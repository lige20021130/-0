import { BrowserRouter, Routes, Route } from 'react-router-dom';
import Layout from './components/Layout';
import Dashboard from './pages/Dashboard';
import Upload from './pages/Upload';
import Process from './pages/Process';
import Skills from './pages/Skills';
import Data from './pages/Data';
import Models from './pages/Models';
import Reviews from './pages/Reviews';
import NotFound from './pages/NotFound';

function App() {
  return (
    <BrowserRouter>
      <Layout>
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/upload" element={<Upload />} />
          <Route path="/process/:pipelineId" element={<Process />} />
          <Route path="/skills" element={<Skills />} />
          <Route path="/data" element={<Data />} />
          <Route path="/reviews" element={<Reviews />} />
          <Route path="/models" element={<Models />} />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </Layout>
    </BrowserRouter>
  );
}

export default App;

