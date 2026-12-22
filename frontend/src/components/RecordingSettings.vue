<script setup lang="ts">
import { ref } from 'vue';
import { HardDrive, FolderOpen, FolderUp, Folder, ChevronRight } from 'lucide-vue-next';
import { useStation, recordingLabel } from '../store';
import Switch from './Switch.vue';
import Modal from './Modal.vue';
const store = useStation();
const storage = defineModel<{ root: string; enabled: boolean }>({ required: true });
defineProps<{ changed: boolean }>();
const folder = ref<{ path: string; parent: string; folders: string[] }>();
const browsing = ref(false);
const browseError = ref('');
async function browse(path: string): Promise<void> {
  if (browsing.value) return;
  browsing.value = true;
  browseError.value = '';
  try {
    const res = await fetch('/api/recording/folders', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Sentries': 'local' },
      body: JSON.stringify({ path }),
    });
    if (!res.ok) throw Error();
    folder.value = await res.json();
  } catch {
    if (!folder.value && path) {
      browsing.value = false;
      return browse('');
    }
    browseError.value = '目录不可访问，请重新选择。';
    if (!folder.value) store.notify(browseError.value);
  } finally {
    browsing.value = false;
  }
}
function choose() {
  if (folder.value?.path) storage.value.root = folder.value.path;
  folder.value = undefined;
}
function child(name: string) {
  const path = folder.value?.path;
  void browse(path ? path.replace(/[\\/]$/, '') + '\\' + name : name);
}
</script>
<template>
  <section class="panel storage">
    <div class="row storage-header">
      <HardDrive />录像服务<span
        :class="[
          'tag',
          store.data.recording.warning ? 'amber' : store.data.recording.active.length ? 'green' : '',
        ]"
        >{{ recordingLabel(store.data.recording) }}</span
      >
      <RouterLink class="btn link push" to="/playback">历史回放<ChevronRight /></RouterLink>
    </div>
    <div class="row setting">
      <div>开启录像<small>摄像机在线时持续录像，无需创建检测任务。关闭浏览器不影响后台录像。</small></div>
      <Switch class="push" v-model="storage.enabled" label="开启录像" />
    </div>
    <div class="storage-path">
      <label for="record-path">存储路径</label>
      <div class="row">
        <input
          id="record-path"
          v-model.trim="storage.root"
          required
          placeholder="输入本地磁盘的完整文件夹路径"
        />
        <button type="button" :disabled="browsing" @click="browse(storage.root)">
          <FolderOpen />选择文件夹
        </button>
      </div>
      <small
        >每个机位按自然日保存长录像。断流、重启或更改画质后可能另起文件。更换目录后，旧文件保留在原位置，仍可查询。</small
      >
    </div>
    <div class="row summary">
      <span class="dim">当前磁盘可用</span
      ><b class="mono">{{
        store.data.recording.free === null
          ? '不可用'
          : (store.data.recording.free / 1073741824).toFixed(1) + ' GiB'
      }}</b>
      <span
        class="tag"
        v-for="cam in store.data.cameras"
        :key="cam.slot"
        :class="store.data.recording.active.includes(cam.slot) ? 'green' : ''"
        >CAM-0{{ cam.slot }} ·
        {{
          store.data.recording.active.includes(cam.slot)
            ? '录像中'
            : cam.state === '在线'
              ? '未录像'
              : cam.state
        }}</span
      >
    </div>
    <small>剩余空间低于 2 GiB 时暂停写入，不会自动删除历史录像。关闭系统会结束录像。</small>
    <small :class="changed ? 'amber' : 'dim'">{{
      changed ? '有未生效的修改，请点击右上角“保存设置”。' : '开关和路径在保存设置后生效。'
    }}</small>
  </section>
  <Teleport to="body">
    <Modal v-if="folder" title="选择录像存储目录" @close="folder = undefined">
      <div class="dialog-form">
        <div class="row">
          <button @click="browse(folder.parent)" :disabled="!folder.path || browsing">
            <FolderUp />上一级
          </button>
          <span class="directory">{{ folder.path || '本地磁盘' }}</span>
        </div>
        <div class="folders">
          <button v-for="name of folder.folders" :key="name" :disabled="browsing" @click="child(name)">
            <Folder />{{ name }}<ChevronRight class="push" />
          </button>
          <div class="empty" v-if="!folder.folders.length">此处没有子目录</div>
        </div>
        <small v-if="browseError" class="amber">{{ browseError }}</small>
        <div class="actions">
          <button @click="folder = undefined">取消</button
          ><button class="primary" :disabled="!folder.path || browsing" @click="choose">选择此文件夹</button>
        </div>
      </div>
    </Modal>
  </Teleport>
</template>
<style scoped>
.storage {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 24rem;
  overflow: auto;
  padding: 22rem 28rem;
}
.storage-header {
  font-size: 22rem;
  font-weight: 600;
}
.setting {
  padding: 22rem 0 28rem;
  border-bottom: 1px solid var(--line);
}
.setting small {
  display: block;
  margin-top: 9rem;
}
.storage-path {
  display: grid;
  gap: 14rem;
  padding: 10rem 0 25rem;
  border-bottom: 1px solid var(--line);
}
.storage-path input {
  width: 0;
  flex: 1;
}
.storage small {
  font-size: 17rem;
  color: var(--dim);
}
.storage .amber {
  color: var(--amber, #ffbb62);
}
.summary {
  flex-wrap: wrap;
}
.directory {
  overflow-wrap: anywhere;
  font-size: 17rem;
}
.folders {
  height: 360rem;
  overflow: auto;
  background: #07131f;
  border: 1px solid var(--line);
  border-radius: 12rem;
}
.folders button {
  width: 100%;
  justify-content: flex-start;
  background: none;
  border: 0;
  border-bottom: 1px solid var(--line);
  border-radius: 0;
}
.folders button:hover {
  background: #113044;
}
</style>
