import { createRouter, createWebHistory } from 'vue-router'
import Home from '../views/Home.vue'
import Process from '../views/MainView.vue'
import SimulationView from '../views/SimulationView.vue'
import SimulationRunView from '../views/SimulationRunView.vue'
import ReportView from '../views/ReportView.vue'
import InteractionView from '../views/InteractionView.vue'
import NovelProcessView from '../views/NovelProcessView.vue'
import NovelChapterView from '../views/NovelChapterView.vue'
import NovelInteractionView from '../views/NovelInteractionView.vue'
import NovelReviewView from '../views/NovelReviewView.vue'
import NovelCheckpointView from '../views/NovelCheckpointView.vue'
import NovelStyleControllerView from '../views/NovelStyleControllerView.vue'

const routes = [
  {
    path: '/',
    name: 'Home',
    component: Home
  },
  {
    path: '/process/:projectId',
    name: 'Process',
    component: Process,
    props: true
  },
  {
    path: '/simulation/:simulationId',
    name: 'Simulation',
    component: SimulationView,
    props: true
  },
  {
    path: '/simulation/:simulationId/start',
    name: 'SimulationRun',
    component: SimulationRunView,
    props: true
  },
  {
    path: '/report/:reportId',
    name: 'Report',
    component: ReportView,
    props: true
  },
  {
    path: '/interaction/:reportId',
    name: 'Interaction',
    component: InteractionView,
    props: true
  },
  {
    path: '/novel/:projectId',
    name: 'NovelProcess',
    component: NovelProcessView,
    props: true
  },
  {
    path: '/novel/:projectId/style',
    name: 'NovelStyleController',
    component: NovelStyleControllerView,
    props: true
  },
  {
    path: '/novel/:projectId/chapter',
    name: 'NovelChapter',
    component: NovelChapterView,
    props: true
  },
  {
    path: '/novel/:projectId/chapter/:chapterId/review',
    name: 'NovelReview',
    component: NovelReviewView,
    props: true
  },
  {
    path: '/novel/:projectId/checkpoints',
    name: 'NovelCheckpoints',
    component: NovelCheckpointView,
    props: true
  },
  {
    path: '/novel/:projectId/interaction/:chapterId',
    name: 'NovelInteraction',
    component: NovelInteractionView,
    props: true
  }
]

const router = createRouter({
  history: createWebHistory(),
  routes
})

export default router
