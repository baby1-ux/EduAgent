<template>
  <div class="exam-submit">
    <el-card>
      <template #header>
        <span>📝 提交试卷</span>
      </template>

      <el-form :model="form" label-width="100px" style="max-width: 560px">
        <el-form-item label="试卷">
          <el-select
            v-model="form.examId"
            filterable
            allow-create
            default-first-option
            placeholder="选择试卷（也可直接粘贴 UUID）"
            style="width: 100%"
            :loading="examsLoading"
          >
            <el-option
              v-for="e in exams"
              :key="e.exam_id"
              :label="e.title || e.exam_id"
              :value="e.exam_id"
            >
              <span>{{ e.title || e.exam_id }}</span>
              <span class="exam-option-id">{{ e.exam_id }}</span>
            </el-option>
          </el-select>
          <div v-if="exams.length" class="upload-tip">
            共 {{ exams.length }} 份可用试卷，选择后自动填入试卷 ID
          </div>
        </el-form-item>
        <el-form-item label="答题文件">
          <el-upload
            ref="uploadRef"
            :auto-upload="false"
            :limit="1"
            accept=".docx"
            :on-change="handleFileChange"
            :on-remove="() => (form.file = null)"
          >
            <el-button :icon="Upload">选择文件</el-button>
            <template #tip>
              <div class="upload-tip">仅支持 .docx 格式，最大 20MB</div>
            </template>
          </el-upload>
        </el-form-item>
        <el-form-item>
          <el-button
            type="primary"
            :loading="loading"
            :disabled="!form.examId || !form.file"
            @click="handleSubmit"
          >
            提交批改
          </el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <!-- 历史提交记录 -->
    <el-card style="margin-top: 16px">
      <template #header>
        <span>历史提交</span>
      </template>
      <el-empty v-if="!recentSubmissions.length" description="暂无提交记录" />
      <el-table v-else :data="recentSubmissions" size="small">
        <el-table-column prop="exam_title" label="试卷" />
        <el-table-column prop="submitted_at" label="提交时间" width="180" />
        <el-table-column label="状态" width="140">
          <template #default="{ row }">
            <el-tag :type="statusType(row.status)" size="small">{{ statusLabel(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="100">
          <template #default="{ row }">
            <el-button
              text
              type="primary"
              size="small"
              @click="router.push(`/exam/${row.submission_id}`)"
            >
              查看结果
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, type UploadFile } from 'element-plus'
import { Upload } from '@element-plus/icons-vue'
import { examApi, type ExamItem, type MySubmissionItem } from '@/api/exam'

const router = useRouter()
const loading = ref(false)
const form = reactive({ examId: '', file: null as File | null })
const recentSubmissions = ref<MySubmissionItem[]>([])
const exams = ref<ExamItem[]>([])
const examsLoading = ref(false)

async function fetchSubmissions() {
  try {
    const { data } = await examApi.listMySubmissions()
    recentSubmissions.value = data.items
  } catch {
    // 忽略
  }
}

async function fetchExams() {
  examsLoading.value = true
  try {
    const { data } = await examApi.listExams()
    exams.value = data.items
  } catch {
    // 忽略：接口不可用时仍可手动粘贴 UUID
  } finally {
    examsLoading.value = false
  }
}

function handleFileChange(file: UploadFile) {
  form.file = file.raw ?? null
}

function statusType(status: string) {
  if (status === 'published') return 'success'
  if (status === 'pending_review') return 'warning'
  if (status === 'submitted') return 'danger'
  return 'info'
}

function statusLabel(status: string) {
  if (status === 'published') return '已发布'
  if (status === 'pending_review') return '等待教师确认'
  if (status === 'ai_processing') return 'AI 批改中'
  if (status === 'submitted') return '处理失败，请重新提交'
  return status
}

async function handleSubmit() {
  if (!form.examId || !form.file) return
  loading.value = true
  try {
    await examApi.submit(form.examId, form.file)
    ElMessage.success('提交成功，AI 正在批改中...')
    form.examId = ''
    form.file = null
    await fetchSubmissions()
  } catch {
    // 错误已由 client 拦截器处理
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  fetchSubmissions()
  fetchExams()
})
</script>

<style scoped>
.exam-submit { max-width: 800px; }
.upload-tip { font-size: 12px; color: #8c8c8c; margin-top: 4px; }
.exam-option-id { float: right; color: #bfbfbf; font-size: 12px; margin-left: 12px; }
</style>
